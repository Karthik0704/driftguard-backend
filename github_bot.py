import os
import time
from github import Github, Auth
from ruamel.yaml import YAML
from io import StringIO

# --- CONFIGURATION ---
# In Cloud, we use Environment Variables. locally we use the string.
GITHUB_TOKEN = os.getenv("GITHUB_TOKEN", "YOUR_EXISTING_TOKEN_HERE") 

# The "Control Center" Repo
TEMPLATE_REPO_NAME = "Karthik0704/driftguard-template" 
CONFIG_FILE_NAME = "driftguard.config.yml"

def get_step_id(step):
    if 'uses' in step:
        return step['uses']
    return step.get('name', 'unknown')

def fetch_config():
    """Reads the user's settings from driftguard.config.yml"""
    print(f"📥 Reading configuration from {TEMPLATE_REPO_NAME}...")
    try:
        repo = g.get_repo(TEMPLATE_REPO_NAME)
        content = repo.get_contents(CONFIG_FILE_NAME)
        config_yaml = YAML().load(content.decoded_content.decode("utf-8"))
        return config_yaml
    except Exception as e:
        print(f"❌ Error fetching config: {e}")
        return None

def fetch_template_steps(filename):
    """Reads the Golden Rule steps"""
    try:
        repo = g.get_repo(TEMPLATE_REPO_NAME)
        content = repo.get_contents(filename)
        data = YAML().load(content.decoded_content.decode("utf-8"))
        return data['jobs']['build']['steps']
    except Exception as e:
        print(f"❌ Error fetching template rules: {e}")
        return []

def process_single_repo(target_repo_name, golden_steps, config):
    print(f"\n🔍 Checking Target: {target_repo_name}")
    try:
        repo = g.get_repo(target_repo_name)
        
        # 1. Get current file
        # Note: We assume the file path is standard. 
        # In a Pro version, users define this in config too.
        file_path = ".github/workflows/deploy.yml"
        
        try:
            contents = repo.get_contents(file_path)
            raw_content = contents.decoded_content.decode("utf-8")
        except:
            print(f"   ⚠️ File {file_path} not found. Skipping.")
            return

        # 2. Parse User File
        yaml = YAML()
        yaml.preserve_quotes = True
        data = yaml.load(raw_content)
        user_steps = data['jobs']['build']['steps']

        # 3. Drift Detection Logic
        # We look for the "Security Scan" specifically (or any new step)
        # For MVP, let's grab the Snyk step from Golden Steps
        snyk_step = None
        for step in golden_steps:
            if 'snyk' in str(step) or 'Security' in str(step):
                snyk_step = step
                break
        
        if not snyk_step: 
            print("   ⚠️ No Snyk rule found in template. Nothing to enforce.")
            return

        # Check if user already has it
        is_compliant = False
        for step in user_steps:
            if 'snyk' in str(step):
                is_compliant = True
                break
        
        if is_compliant:
            print("   ✅ Repo is compliant.")
            return

        # 4. Patching
        print("   🛠 Drift detected. Applying Fix...")
        
        # Insert after checkout
        insert_idx = 0
        for i, step in enumerate(user_steps):
            if 'checkout' in str(step):
                insert_idx = i + 1
                break
        user_steps.insert(insert_idx, snyk_step)

        # 5. Open PR
        stream = StringIO()
        yaml.dump(data, stream)
        new_content = stream.getvalue()
        
        branch = config.get('branch_name', 'fix/drift-correction')
        
        try:
            # Create Branch
            sb = repo.get_branch("main")
            repo.create_git_ref(ref=f"refs/heads/{branch}", sha=sb.commit.sha)
            
            # Commit
            repo.update_file(
                path=file_path,
                message="chore: DriftGuard Auto-Fix",
                content=new_content,
                sha=contents.sha,
                branch=branch
            )
            
            # PR
            pr = repo.create_pull(
                title=config.get('pr_title', 'DriftGuard Update'),
                body="Automated compliance update.",
                head=branch,
                base="main"
            )
            print(f"   🚀 PR Created: {pr.html_url}")
            
        except Exception as e:
            print(f"   ❌ Could not create PR (Branch exists?): {e}")

    except Exception as e:
        print(f"   ❌ Critical error processing {target_repo_name}: {e}")

def run_bot():
    print("🤖 Bot Orchestrator Starting...")
    global g
    
    # Check for Environment Variable first (Cloud), else use hardcoded (Local)
    token = os.getenv("GITHUB_TOKEN", GITHUB_TOKEN)
    auth = Auth.Token(token)
    g = Github(auth=auth)

    # 1. Read Config
    config = fetch_config()
    if not config: return

    # 2. Read Golden Rules
    golden_steps = fetch_template_steps(config['source_file'])
    
    # 3. Loop through Targets
    targets = config.get('targets', [])
    print(f"🎯 Found {len(targets)} repositories to manage.")
    
    for target in targets:
        process_single_repo(target, golden_steps, config)
        time.sleep(1) # Be nice to GitHub API

if __name__ == "__main__":
    run_bot()
