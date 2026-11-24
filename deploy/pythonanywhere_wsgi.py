"""
WSGI file for PythonAnywhere: a reference copy (see README, "Deploying").

PythonAnywhere starts the website by running a WSGI file it keeps on the
server. Open the Web tab, click the "WSGI configuration file" link,
replace everything in it with this file, then fill in the two values marked
below. The real file stays on the server and NOT in this repo, because it
holds the secret key.
"""
import os
import sys

# 1. Change YOUR_USERNAME to your PythonAnywhere username.
PROJECT_DIR = "/home/YOUR_USERNAME/FInal-Project-Website"
if PROJECT_DIR not in sys.path:
    sys.path.insert(0, PROJECT_DIR)

# 2. Paste a long random secret. Generate one in a PythonAnywhere Bash console with:
#       python3 -c "import secrets; print(secrets.token_hex(32))"
#    It signs the login cookies; anyone who knows it could forge a login.
os.environ["SECRET_KEY"] = "PASTE-THE-RANDOM-STRING-HERE"
os.environ["SECURE_COOKIES"] = "1"      # the live site runs on https

from app import create_app  # noqa: E402  (must come after the settings above)

application = create_app()   # PythonAnywhere looks for a variable named "application"
