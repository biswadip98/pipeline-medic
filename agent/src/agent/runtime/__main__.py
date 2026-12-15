"""python -m agent.runtime: the container's start command."""

import uvicorn

from agent.runtime.app import create_app

# 0.0.0.0 is what the AgentCore contract asks for; the platform, not the container, is
# what can reach the port
uvicorn.run(create_app(), host="0.0.0.0", port=8080, log_config=None, access_log=False)
