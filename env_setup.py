"""
Loads .env into os.environ before anything else runs.
Import this FIRST in any entrypoint (server, eval runner, scripts).
"""
from dotenv import load_dotenv
load_dotenv()
