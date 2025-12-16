import os
import time
import copy
from github import Github, Auth, GithubException
from ruamel.yaml import YAML
from io import StringIO

# --- CONFIGURATION (Production Ready) ---
# In Cloud, this pulls from your Render Environment Variables
GITHUB_TOKEN = os.getenv("GITHUB_TOKEN", "YOUR_EXISTING_TOKEN_HERE") 

# The "Control Center" Repo
TEMPLATE_REPO_NAME = "Karthik0704/driftguard-template" 
CONFIG_FILE_NAME = "driftguard.config.yml"

# --- HELPER FUNCTIONS ---

def get_step_identity(step):
    """
    Returns a unique ID for a step to find it in another file.
    Priority: 'uses' (e.g., actions/checkout), then 'name'.
    """
    if 'uses' in step:
        # returns 'actions/checkout' from 'actions/checkout@v4'
        return step['uses'].split('@')[0] 
    return step.get('name', 'unknown_step')

def steps_are_equal(golden_step, user_step):
    """
    The Brain: Compares two steps to see if they are functionally identical.
    Checks version tags (@v4) and arguments (with:).
    """
    # 1. Check Version (e.g. @v1 vs @v2)
    if golden_step.get('uses') != user_step.get('uses'):
        return False
    
    # 2. Check Arguments (The 'with' block)
    golden_args = golden_step.get('with', {})
    user_args = user_step.get('with', {})
    
    # We strictly enforce that User MUST have all Golden args
    for key, value in golden_args.items():
        if str(user_args.get(key)) != str(value):
            return False
            
    return True

# --- CORE LOGIC ---

def fetch_config(g):
    print(f"📥 Reading Policy Config from {TEMPLATE_REPO_NAME}...")
    try:
        repo = g.get_repo(TEMPLATE_REPO_NAME)
        content = repo.get_contents(CONFIG_FILE_NAME)
        return YAML().load(content.decoded_content.decode("utf-8"))
    except Exception as e:
        print(f"❌ Config Error: {e}")
        return None

def fetch_golden_steps(g, filename):
    try:
        repo = g.get_repo(TEMPLATE_REPO_NAME)
        content = repo.get_contents(filename)
        data = YAML().load(content.decoded_content.decode("utf-8"))
        return data['jobs']['build']['steps']
    except Exception as e:
        print(f"❌ Template Error: {e}")
        return []

def reconcile_repo(g, target_repo_name, golden_steps, config):
    print(f"\n🔍 Scanning Target: {target_repo_name}")
    
    try:
        repo = g.get_repo(target_repo_name)
        file_path = ".github/workflows/deploy.yml" # Future: Read from config
        
        # 1. Fetch User Content
        try:
            contents = repo.get_contents(file_path)
            raw_content = contents.decoded_content.decode("utf-8")
        except:
            print(f"   ⚠️ Pipeline file not found. Skipping.")
            return

        # 2. Parse YAML (Preserving Comments)
        yaml = YAML()
        yaml.preserve_quotes = True
        data = yaml.load(raw_content)
        
        # Safety Check: Structure exists?
        if 'jobs' not in data or 'build' not in data['jobs']:
            print("   ⚠️ YAML structure unknown. Skipping.")
            return
            
        user_steps = data['jobs']['build']['steps']
        is_dirty = False # Tracks if we made any changes

        # 3. THE RECONCILIATION LOOP (The "State Manager")
        print("   ⚖️  Comparing State against Golden Template...")
        
        for golden_step in golden_steps:
            g_id = get_step_identity(golden_step)
            
            # Search for this step in User's file
            match_index = -1
            for i, u_step in enumerate(user_steps):
                if get_step_identity(u_step) == g_id:
                    match_index = i
                    break
            
            if match_index == -1:
                # CASE A: Step is MISSING -> Inject it
                print(f"      🔸 Missing Resource: {g_id}. Injecting...")
                # Smart Insert: Try to put it after 'checkout' if possible
                insert_idx = 0
                for i, step in enumerate(user_steps):
                    if 'checkout' in get_step_identity(step):
                        insert_idx = i + 1
                        break
                user_steps.insert(insert_idx, copy.deepcopy(golden_step))
                is_dirty = True
            
            else:
                # CASE B: Step EXISTS -> Check for Drift (Versions/Args)
                user_step = user_steps[match_index]
                if not steps_are_equal(golden_step, user_step):
                    print(f"      ⚠️  Drift Detected in {g_id}. Enforcing Compliance...")
                    # Overwrite the step with the Golden version
                    user_steps[match_index] = copy.deepcopy(golden_step)
                    is_dirty = True

        if not is_dirty:
            print("   ✅ Repository is Fully Compliant. No action needed.")
            return

        # 4. COMMIT & PUSH (Robust Handling)
        print("   🛠 Applying State Updates...")
        stream = StringIO()
        yaml.dump(data, stream)
        new_content = stream.getvalue()
        
        branch_name = config.get('branch_name', 'fix/compliance-update')
        
        # Auto-Clean: Delete old branch if it exists (Fixes 'Reference already exists')
        try:
            ref = repo.get_git_ref(f"heads/{branch_name}")
            ref.delete()
            print("      (Cleaned up old branch)")
        except:
            pass # Branch didn't exist, all good

        # Create fresh branch
        sb = repo.get_branch("main")
        repo.create_git_ref(ref=f"refs/heads/{branch_name}", sha=sb.commit.sha)
        
        repo.update_file(
            path=file_path,
            message="chore: Enforce Golden Template Compliance",
            content=new_content,
            sha=contents.sha,
            branch=branch_name
        )
        
        # Open PR
        try:
            pr = repo.create_pull(
                title=config.get('pr_title', '🔐 Security & Compliance Update'),
                body="DriftGuard has detected configuration drift. This PR aligns the repository with the Master Template.",
                head=branch_name,
                base="main"
            )
            print(f"   🚀 PR Created: {pr.html_url}")
        except GithubException as e:
            if "A pull request already exists" in str(e):
                print("   ℹ️  PR already exists. Updated the code in place.")
            else:
                print(f"   ❌ PR Error: {e}")

    except Exception as e:
        print(f"   ❌ Critical Repo Error: {e}")

# --- ORCHESTRATOR ---

def run_bot():
    print("🤖 DriftGuard Engine v2.0 Starting...")
    
    # Auth
    token = os.getenv("GITHUB_TOKEN", GITHUB_TOKEN)
    if "YOUR_EXISTING" in token:
        print("❌ FATAL: GITHUB_TOKEN not set. Check your code or Environment Variables.")
        return

    auth = Auth.Token(token)
    g = Github(auth=auth)

    # 1. Load State Definition
    config = fetch_config(g)
    if not config: return

    # 2. Load Golden Rules
    golden_steps = fetch_golden_steps(g, config['source_file'])
    
    # 3. Execute Reconciliation
    targets = config.get('targets', [])
    print(f"🎯 Managing State for {len(targets)} repositories.")
    
    for target in targets:
        reconcile_repo(g, target, golden_steps, config)

if __name__ == "__main__":
    run_bot()
