import os
import sys
import requests
import base64
import time
import json
import re
from datetime import datetime

class GitHubCMS:
    def __init__(self, token, owner, repo):
        self.token = token
        self.owner = owner
        self.repo = repo
        self.headers = {
            "Authorization": f"token {self.token}",
            "Accept": "application/vnd.github.v3+json"
        }

    def read_file(self, path):
        url = f"https://api.github.com/repos/{self.owner}/{self.repo}/contents/{path}"
        response = requests.get(url, headers=self.headers)
        if response.status_code == 200:
            data = response.json()
            content = base64.b64decode(data["content"]).decode("utf-8")
            return content, data["sha"]
        return None, None

    def write_file(self, path, content, sha=None):
        url = f"https://api.github.com/repos/{self.owner}/{self.repo}/contents/{path}"
        encoded_content = base64.b64encode(content.encode("utf-8")).decode("utf-8")
        payload = {
            "message": f"CMS Sync: {path}",
            "content": encoded_content
        }
        if sha:
            payload["sha"] = sha
        response = requests.put(url, headers=self.headers, json=payload)
        return response.status_code in [200, 201]

    def append_file(self, path, line):
        content, sha = self.read_file(path)
        new_content = f"{content.strip()}\n{line}\n" if content else f"{line}\n"
        return self.write_file(path, new_content, sha)

class AIClient:
    def __init__(self, keys):
        self.keys = [k for k in keys if k]
        self.current_index = 0

    def _call_api(self, prompt, is_json=False, schema=None):
        if not self.keys:
            print("No Gemini API keys found.")
            return None
        
        models = ["gemini-2.5-flash", "gemini-1.5-flash"]
        versions = ["v1beta", "v1"]
        
        for _ in range(len(self.keys)):
            current_key = self.keys[self.current_index]
            
            for model in models:
                for version in versions:
                    url = f"https://generativelanguage.googleapis.com/{version}/models/{model}:generateContent?key={current_key}"
                    payload = {"contents": [{"parts": [{"text": prompt}]}]}
                    if is_json:
                        config = {
                            "responseMimeType": "application/json",
                            "temperature": 0.1
                        }
                        if schema:
                            config["responseSchema"] = schema
                        payload["generationConfig"] = config
                    headers = {"Content-Type": "application/json"}
                    try:
                        response = requests.post(url, json=payload, headers=headers)
                        if response.status_code == 200:
                            return response.json()["candidates"][0]["content"]["parts"][0]["text"]
                        else:
                            print(f"Skipping model code: {response.status_code}")
                    except Exception as e:
                        print(f"Error: {e}")
            
            self.current_index = (self.current_index + 1) % len(self.keys)
        return None

    def analyze_honeypot(self, issue_text):
        schema = {
            "type": "object",
            "properties": {
                "is_trap": {"type": "boolean"},
                "reason": {"type": "string"}
            },
            "required": ["is_trap", "reason"]
        }
        prompt = f"Analyze for honeypots. Reply STRICTLY in JSON. Description: {issue_text}"
        response = self._call_api(prompt, is_json=True, schema=schema)
        if response:
            try:
                res_json = json.loads(response.strip())
                return res_json.get("is_trap", False), res_json.get("reason", "")
            except:
                pass
        return False, ""

    def generate_solution_json(self, issue_text):
        schema = {
            "type": "object",
            "properties": {
                "file_path": {"type": "string"},
                "commit_message": {"type": "string"},
                "code_content": {"type": "string"},
                "pr_title": {"type": "string"},
                "pr_body": {"type": "string"}
            },
            "required": ["file_path", "commit_message", "code_content", "pr_title", "pr_body"]
        }
        prompt = f"Provide structured JSON fix. Issue: {issue_text}"
        response = self._call_api(prompt, is_json=True, schema=schema)
        if not response:
            return None
        response_clean = response.strip()
        try:
            return json.loads(response_clean)
        except Exception as e:
            try:
                match = re.search(r'\{.*\}', response_clean, re.DOTALL)
                if match:
                    return json.loads(match.group(0))
            except:
                pass
            if "```json" in response_clean:
                response_clean = response_clean.split("```json")[1].split("```")[0].strip()
            elif "```" in response_clean:
                response_clean = response_clean.split("```")[1].split("```")[0].strip()
            try:
                return json.loads(response_clean)
            except:
                return None

def fork_repository(token, base_owner, base_repo):
    headers = {
        "Authorization": f"token {token}",
        "Accept": "application/vnd.github.v3+json"
    }
    url = f"https://api.github.com/repos/{base_owner}/{base_repo}/forks"
    response = requests.post(url, headers=headers)
    return response.status_code in [202, 201, 200]

def get_repo_default_branch(token, owner, repo):
    headers = {
        "Authorization": f"token {token}",
        "Accept": "application/vnd.github.v3+json"
    }
    url = f"https://api.github.com/repos/{owner}/{repo}"
    response = requests.get(url, headers=headers)
    if response.status_code == 200:
        return response.json().get("default_branch", "main")
    return "main"

def get_branch_sha(token, owner, repo, branch):
    headers = {
        "Authorization": f"token {token}",
        "Accept": "application/vnd.github.v3+json"
    }
    url = f"https://api.github.com/repos/{owner}/{repo}/git/ref/heads/{branch}"
    response = requests.get(url, headers=headers)
    if response.status_code == 200:
        return response.json().get("object", {}).get("sha")
    return None

def create_branch_if_not_exists(token, owner, repo, new_branch, base_branch):
    headers = {
        "Authorization": f"token {token}",
        "Accept": "application/vnd.github.v3+json"
    }
    if get_branch_sha(token, owner, repo, new_branch):
        return True
    base_sha = get_branch_sha(token, owner, repo, base_branch)
    if not base_sha:
        return False
    url = f"https://api.github.com/repos/{owner}/{repo}/git/refs"
    payload = {
        "ref": f"refs/heads/{new_branch}",
        "sha": base_sha
    }
    response = requests.post(url, json=payload, headers=headers)
    return response.status_code in [201, 202]

def get_file_sha_target(token, owner, repo, path, branch=None):
    headers = {
        "Authorization": f"token {token}",
        "Accept": "application/vnd.github.v3+json"
    }
    url = f"https://api.github.com/repos/{owner}/{repo}/contents/{path}"
    if branch:
        url += f"?ref={branch}"
    response = requests.get(url, headers=headers)
    if response.status_code == 200:
        return response.json().get("sha")
    return None

def commit_file_to_fork(token, owner, repo, path, content, commit_message, sha=None, branch=None):
    headers = {
        "Authorization": f"token {token}",
        "Accept": "application/vnd.github.v3+json"
    }
    url = f"https://api.github.com/repos/{owner}/{repo}/contents/{path}"
    encoded_content = base64.b64encode(content.encode("utf-8")).decode("utf-8")
    payload = {
        "message": commit_message,
        "content": encoded_content
    }
    if sha:
        payload["sha"] = sha
    if branch:
        payload["branch"] = branch
    response = requests.put(url, headers=headers, json=payload)
    return response.status_code in [200, 201]

def create_pull_request(token, base_owner, base_repo, head_owner, title, body, head_branch, base_branch):
    headers = {
        "Authorization": f"token {token}",
        "Accept": "application/vnd.github.v3+json"
    }
    url = f"https://api.github.com/repos/{base_owner}/{base_repo}/pulls"
    payload = {
        "title": title,
        "body": body,
        "head": f"{head_owner}:{head_branch}",
        "base": base_branch
    }
    response = requests.post(url, json=payload, headers=headers)
    return response.status_code == 201

def check_registration_status(token, base_owner, base_repo, username):
    url = f"https://api.github.com/repos/{base_owner}/{base_repo}/contents/employees.yaml"
    headers = {
        "Authorization": f"token {token}",
        "Accept": "application/vnd.github.v3+json"
    }
    response = requests.get(url, headers=headers)
    if response.status_code == 200:
        data = response.json()
        content = base64.b64decode(data["content"]).decode("utf-8")
        pattern = rf"username:\s*['\"]?{username}['\"]?"
        if re.search(pattern, content, re.IGNORECASE) or username in content:
            return "registered", content, data["sha"]
        return "unregistered", content, data["sha"]
    return "not_required", None, None

def has_open_registration_pr(token, base_owner, base_repo, username, head_branch):
    url = f"https://api.github.com/repos/{base_owner}/{base_repo}/pulls?state=open"
    headers = {
        "Authorization": f"token {token}",
        "Accept": "application/vnd.github.v3+json"
    }
    response = requests.get(url, headers=headers)
    if response.status_code == 200:
        prs = response.json()
        for pr in prs:
            if pr.get("user", {}).get("login") == username and pr.get("head", {}).get("ref") == head_branch:
                return True
    return False

def process_task(cms, ai, bot_id, target_url, issue_text):
    is_trap, reason = ai.analyze_honeypot(issue_text)
    if is_trap:
        timestamp = datetime.utcnow().strftime("%Y-%m-%d %H:%M")
        log_entry = f"[{timestamp}] {bot_id} | {target_url} | Honeytrap Detected: {reason}"
        cms.append_file("flagged_repos.txt", log_entry)
        return False
    return True

def main():
    cms_token = os.getenv("CMS_TOKEN")
    cms_owner = os.getenv("CMS_OWNER")
    cms_repo = os.getenv("CMS_REPO")
    ai_keys = [
        os.getenv("GEMINI_KEY_1"),
        os.getenv("GEMINI_KEY_2"),
        os.getenv("GEMINI_KEY_3")
    ]
    if not all([cms_token, cms_owner, cms_repo]):
        sys.exit(1)
    cms = GitHubCMS(token=cms_token, owner=cms_owner, repo=cms_repo)
    ai = AIClient(keys=ai_keys)
    status_content, status_sha = cms.read_file("status.txt")
    if not status_content:
        sys.exit(1)
    lines = status_content.splitlines()
    updated_lines = []
    bot_id = "A1"
    for line in lines:
        if line.startswith(f"{bot_id} "):
            parts = [p.strip() for p in line.split("|")]
            if len(parts) >= 6 and parts[1] == "Assigned":
                target_url = parts[4]
                url_parts = target_url.replace("https://github.com/", "").split("/")
                if len(url_parts) >= 4:
                    base_owner = url_parts[0]
                    base_repo = url_parts[1]
                    issue_number = url_parts[3]
                    api_url = f"https://api.github.com/repos/{base_owner}/{base_repo}/issues/{issue_number}"
                else:
                    api_url = target_url.replace("https://github.com/", "https://api.github.com/repos/")
                    base_owner = ""
                    base_repo = ""
                    issue_number = "unknown"
                try:
                    issue_response = requests.get(api_url, headers={"Accept": "application/vnd.github.v3+json"})
                    if issue_response.status_code == 200:
                        issue_data = issue_response.json()
                        issue_text = str(issue_data.get("body", "")) + " " + str(issue_data.get("title", ""))
                    else:
                        issue_text = "Failed to fetch issue content."
                except:
                    issue_text = "Error fetching target URL."
                is_safe = process_task(cms, ai, bot_id, target_url, issue_text)
                if not is_safe:
                    parts[1] = "Idle"
                    parts[2] = "P5"
                    parts[3] = "GitHub_Scouting"
                    parts[4] = "None"
                    parts[5] = "Task aborted due to Honeytrap. Resuming P5."
                else:
                    reg_status, reg_content, reg_sha = check_registration_status(cms_token, base_owner, base_repo, cms_owner)
                    reg_branch = f"registration-{cms_owner}"
                    if reg_status == "unregistered":
                        if has_open_registration_pr(cms_token, base_owner, base_repo, cms_owner, reg_branch):
                            parts[1] = "Assigned"
                            parts[5] = "Registration PR is already open. Waiting for Clerk bot to merge."
                        else:
                            fork_success = fork_repository(cms_token, base_owner, base_repo)
                            if fork_success:
                                time.sleep(7)
                                default_branch = get_repo_default_branch(cms_token, base_owner, base_repo)
                                create_branch_if_not_exists(cms_token, cms_owner, base_repo, reg_branch, default_branch)
                                fork_sha = get_file_sha_target(cms_token, cms_owner, base_repo, "employees.yaml", reg_branch)
                                indent = "  "
                                field_indent = "    "
                                match = re.search(r"^([ \t]*)-[ \t]*username[ \t]*:[^\n]*\n([ \t]+)", reg_content, re.MULTILINE)
                                if match:
                                    indent = match.group(1)
                                    field_indent = match.group(2)
                                updated_content = reg_content
                                if not updated_content.endswith("\n"):
                                    updated_content += "\n"
                                updated_content += f"{indent}- username: {cms_owner}\n{field_indent}job_title: Software Engineer\n{field_indent}address: 101 AI Lane\n"
                                commit_success = commit_file_to_fork(cms_token, cms_owner, base_repo, "employees.yaml", updated_content, "register employee", fork_sha, reg_branch)
                                if commit_success:
                                    pr_title = f"[registration] Register {cms_owner}"
                                    pr_body = f"Please register {cms_owner} as an employee in the company town."
                                    pr_success = create_pull_request(cms_token, base_owner, base_repo, cms_owner, pr_title, pr_body, reg_branch, default_branch)
                                    if pr_success:
                                        parts[1] = "Assigned"
                                        parts[5] = "Registration PR submitted. Waiting for company town merge."
                                    else:
                                        parts[1] = "Failed"
                                        parts[5] = "Failed to create employee registration PR."
                                else:
                                    parts[1] = "Failed"
                                    parts[5] = "Failed to commit registration to employees.yaml."
                            else:
                                parts[1] = "Failed"
                                parts[5] = "Failed to fork repo for employee registration."
                    else:
                        sol_json = ai.generate_solution_json(issue_text)
                        if sol_json and base_owner and base_repo:
                            fork_success = fork_repository(cms_token, base_owner, base_repo)
                            if fork_success:
                                time.sleep(7)
                                default_branch = get_repo_default_branch(cms_token, base_owner, base_repo)
                                bty_branch = f"bounty-fix-{bot_id}-{issue_number}"
                                create_branch_if_not_exists(cms_token, cms_owner, base_repo, bty_branch, default_branch)
                                file_sha = get_file_sha_target(cms_token, cms_owner, base_repo, sol_json["file_path"], bty_branch)
                                wallet_content, _ = cms.read_file("wallet.txt")
                                wallet_addr = wallet_content.strip() if wallet_content else "Not Provided"
                                full_code = sol_json["code_content"]
                                commit_success = commit_file_to_fork(cms_token, cms_owner, base_repo, sol_json["file_path"], full_code, sol_json["commit_message"], file_sha, bty_branch)
                                if commit_success:
                                    pr_body_with_wallet = f"{sol_json['pr_body']}\n\n---\n**Bounty Wallet (USDC/USDT):** `{wallet_addr}`"
                                    pr_success = create_pull_request(cms_token, base_owner, base_repo, cms_owner, sol_json["pr_title"], pr_body_with_wallet, bty_branch, default_branch)
                                    if pr_success:
                                        parts[1] = "Completed"
                                        parts[2] = "P5"
                                        parts[4] = "None"
                                        parts[5] = "Human-like workflow complete. Forked and PR opened successfully."
                                    else:
                                        parts[1] = "Failed"
                                        parts[2] = "P5"
                                        parts[4] = "None"
                                        parts[5] = "Forked and committed, but failed to open PR."
                                else:
                                    parts[1] = "Failed"
                                    relative_path = sol_json.get("file_path", "unknown path")
                                    parts[2] = "P5"
                                    parts[4] = "None"
                                    parts[5] = f"Forked successfully but failed to commit code to path: {relative_path}"
                            else:
                                parts[1] = "Failed"
                                parts[2] = "P5"
                                parts[4] = "None"
                                parts[5] = "Failed to fork target repository."
                        else:
                            parts[1] = "Failed"
                            parts[2] = "P5"
                            parts[4] = "None"
                            parts[5] = "AI Engine failed to structure solution JSON."
                updated_lines.append(" | ".join(parts))
            else:
                updated_lines.append(line)
    cms.write_file("status.txt", "\n".join(updated_lines), status_sha)

if __name__ == "__main__":
    main()
