from flask import Flask
import os

app = Flask(__name__)

@app.route("/")
def hello_world():
    return "<p>Hello, World!</p>"

@app.route("/health")
def health():
    if os.getenv("FAIL_HEALTH") == "true":
        return "FAIL", 500
    return "OK", 200

if __name__ == "__main__":
    app.run(
        host="0.0.0.0",
        port=5000
    )
