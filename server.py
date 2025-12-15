from flask import Flask, request, jsonify
import github_bot  # Importing your existing bot logic

app = Flask(__name__)

@app.route('/', methods=['GET'])
def home():
    return "DriftGuard Sentinel is Online 🟢"

# This is the door GitHub will knock on
@app.route('/webhook', methods=['POST'])
def webhook():
    print("📩 Signal received from GitHub!")
    data = request.json
    
    # We only care if the "Template" was pushed to
    if 'ref' in data and 'refs/heads/main' in data['ref']:
        print("🔔 Template Change Detected! Waking up the Bot...")
        
        # TRIGGER THE LOGIC
        # (In real life, we would loop through many repos here)
        github_bot.run_bot() 
        
        return jsonify({"status": "Drift Check Started"}), 200
        
    return jsonify({"status": "Ignored (Not a main branch push)"}), 200

if __name__ == '__main__':
    # CHANGED: Use port 3000 to avoid Mac AirPlay conflict
    app.run(port=3000, debug=True)
