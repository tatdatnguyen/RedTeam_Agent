"""
Paste vào terminal để smoke-test browser-use API.
Không chạy browser thật — chỉ inspect structure.
"""
import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

# --- Mock LLM để không cần API key ---
mock_llm = MagicMock()
mock_llm.ainvoke = AsyncMock(return_value=MagicMock(content="done"))

# --- Mock AgentHistoryList để inspect structure ---
with patch("browser_use.Agent.__init__", return_value=None), \
     patch("browser_use.Agent.run", new_callable=AsyncMock) as mock_run:

    # Tạo mock history với 1 action mẫu
    mock_action = MagicMock()
    mock_action.model_dump.return_value = {"go_to_url": {"url": "http://example.com"}}

    mock_result = MagicMock()
    mock_result.extracted_content = "Example page content"
    mock_result.error = None
    mock_result.is_done = False

    mock_step = MagicMock()
    mock_step.model_output.action = [mock_action]
    mock_step.result = [mock_result]

    mock_history = MagicMock()
    mock_history.history = [mock_step]
    mock_history.final_result.return_value = "Task completed"
    mock_history.is_done.return_value = True
    mock_history.action_names.return_value = ["go_to_url"]
    mock_run.return_value = mock_history

    from browser_use import Agent
    agent = Agent.__new__(Agent)
    history = asyncio.run(agent.run(max_steps=10))

    print("=== AgentHistoryList ===")
    print(f"  is_done     : {history.is_done()}")
    print(f"  final_result: {history.final_result()}")
    print(f"  action_names: {history.action_names()}")

    print("\n=== Step 0 ===")
    for h in history.history:
        for action in h.model_output.action:
            d = action.model_dump()
            name = [k for k in d if k != "interacted_element"][0]
            print(f"  action.name  : {name}")
            print(f"  action.params: {d[name]}")
        for result in h.result:
            print(f"  result.content: {result.extracted_content}")
            print(f"  result.error  : {result.error}")