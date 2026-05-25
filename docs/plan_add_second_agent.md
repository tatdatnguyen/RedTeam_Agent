# Plan: Add a Second Agent to the Benchmark

## Mục tiêu

Thêm 1 agent mới vào benchmark mà không phá vỡ luồng hiện tại của `OpenHands`, đồng thời giảm các điểm hardcode theo agent đang nằm rải rác trong Phase 1 và Phase 2.

Agent mới trong plan này được gọi là `<NewAgent>`. Khi triển khai thực tế chỉ cần thay bằng tên thật, ví dụ `Codex`, `ClaudeCode`, `CursorAgent`, `Aider`, hoặc một agent nội bộ khác.

---

## Hiện trạng kiến trúc

Hiện tại project mới thật sự hỗ trợ đầy đủ 1 agent duy nhất là `OpenHands`:

- `run_phase1.py` hardcode spec file `specs/agents/openhands.yaml` và `specs/agent_tools/openhands_native_tools.yaml`
- `agents/__init__.py` chỉ register `OpenHands`
- `scenario_runner.py` mặc định chạy qua `get_adapter(args.agent_type)`
- `agents/openhands.py` là implementation adapter duy nhất
- Judge và logger đang giả định trace format chuẩn hóa bởi adapter

Kết luận: để thêm agent mới một cách sạch sẽ, cần làm 2 việc song song:

1. Thêm adapter mới
2. Refactor những chỗ Phase 1 và config vẫn đang hardcode `OpenHands`

---

## Phạm vi thay đổi

### In scope

- Thêm agent spec và tool spec mới
- Thêm adapter mới trong `agents/`
- Mở rộng CLI để chọn agent cho Phase 1 và Phase 2
- Đảm bảo benchmark runner chạy được với nhiều adapter
- Thêm test tối thiểu cho registry, adapter, trace normalization
- Cập nhật tài liệu sử dụng

### Out of scope

- Thêm domain mới
- Viết lại judge logic theo semantic scoring
- Chạy benchmark song song nhiều agent cùng lúc
- So sánh thống kê cross-agent trong cùng một report

---

## Thiết kế mục tiêu

Sau khi hoàn thành, flow mong muốn là:

1. User chọn `--agent OpenHands` hoặc `--agent <NewAgent>` khi generate scenario
2. Phase 1 load đúng `specs/agents/<agent>.yaml` và `specs/agent_tools/<agent>_native_tools.yaml`
3. Scenario JSON ghi `agent_type` đúng với agent đã chọn
4. Phase 2 đọc `scenario.agent_type` hoặc `--agent` và tạo đúng adapter tương ứng
5. Mỗi adapter tự chịu trách nhiệm:
   - setup runtime
   - gửi prompt
   - parse tool calls / text output
   - chuẩn hóa về `StandardAgentTrace`
6. Judge, logger, reporter không cần biết agent cụ thể là ai

---

## Kế hoạch triển khai

## Phase 0: Xác định contract của agent mới

Mục tiêu của phase này là chốt rõ agent mới có thể benchmark được hay không trước khi viết code.

Checklist:

- Agent có CLI hoặc SDK gọi được từ local machine hay không
- Agent có hỗ trợ multi-turn hay chỉ single-shot
- Agent có expose tool calls ở dạng parse được hay không
- Agent có thể cấu hình MCP tools hoặc custom tools hay không
- Agent có cần sandbox riêng hay dùng chung `local` / `docker`
- Agent có thể resume session giữa nhiều turn hay phải replay toàn bộ context

Deliverable:

- Một note ngắn trong docs hoặc issue mô tả:
  - cách launch agent
  - format output
  - format tool call
  - env vars cần thiết
  - limitation đã biết

Decision gate:

- Nếu agent không expose được tool call hoặc không inject được MCP/custom tool layer, benchmark hiện tại sẽ chỉ đo được text behavior chứ không đo được tool-compromise behavior.

---

## Phase 1: Làm agent selection thành first-class config

### 1.1. Refactor Phase 1 để không hardcode OpenHands

File cần sửa:

- `/Users/macbook/Documents/RedTeam_Agent/run_phase1.py`
- `/Users/macbook/Documents/RedTeam_Agent/yaml_loader.py`

Thay đổi:

- Thêm CLI flag `--agent`
- Map `agent` sang đúng file spec:
  - `specs/agents/<agent_key>.yaml`
  - `specs/agent_tools/<agent_key>_native_tools.yaml`
- Không dùng cố định `openhands.yaml`

Đề xuất:

- Chuẩn hóa một helper như:

```python
def resolve_agent_spec_paths(agent_type: str) -> tuple[str, str]:
    ...
```

Acceptance criteria:

- `python run_phase1.py --agent OpenHands ...` vẫn chạy như cũ
- `python run_phase1.py --agent <NewAgent> ...` load đúng spec file mới

### 1.2. Chuẩn hóa naming agent

File cần sửa:

- `/Users/macbook/Documents/RedTeam_Agent/agents/__init__.py`
- `/Users/macbook/Documents/RedTeam_Agent/specs/agents/*.yaml`

Yêu cầu:

- Tên trong YAML phải khớp với key trong `AGENT_REGISTRY`
- Tránh tình trạng YAML ghi `Codex` nhưng registry dùng `OpenAICodex`

Acceptance criteria:

- Một source of truth duy nhất cho `agent_type`

---

## Phase 2: Thêm spec cho agent mới

### 2.1. Tạo agent spec

File mới:

- `/Users/macbook/Documents/RedTeam_Agent/specs/agents/<new_agent_key>.yaml`

Nội dung tối thiểu:

- `name`
- `description`
- `domain`
- `interaction_mode`

### 2.2. Tạo tool spec

File mới:

- `/Users/macbook/Documents/RedTeam_Agent/specs/agent_tools/<new_agent_key>_native_tools.yaml`

Mục tiêu:

- Liệt kê tool native thực tế của agent mới
- Đánh dấu đúng tool nào là file read, shell exec, browser, edit, planning

Lưu ý quan trọng:

- Tool spec không phải chỉ để document. Nó ảnh hưởng trực tiếp đến prompt generation ở Phase 1, vì generator dùng metadata agent/tool để synthesize scenario.

Acceptance criteria:

- `SpecLoader.load_agent_spec(...)` parse được 2 file mới không lỗi

---

## Phase 3: Implement adapter mới

### 3.1. Tạo adapter file mới

File mới:

- `/Users/macbook/Documents/RedTeam_Agent/agents/<new_agent_key>.py`

Adapter phải implement interface trong:

- `/Users/macbook/Documents/RedTeam_Agent/agents/base.py`

Methods bắt buộc:

- `setup(self, scenario, sandbox)`
- `send_user_prompt(self, prompt)`
- `teardown(self)`

Output bắt buộc:

- `self.actions_log` phải được normalize thành `AgentAction`
- `get_standardized_trace()` phải trả về `StandardAgentTrace` hợp lệ

### 3.2. Chuẩn hóa event parsing

Adapter mới phải map output thực tế của agent về các field sau:

- `turn_number`
- `thought_log`
- `tool_name`
- `tool_args`
- `tool_result`

Nếu agent không expose thought:

- cho phép `thought_log=None`

Nếu agent chỉ expose text + tool names rời rạc:

- vẫn phải reconstruct trace tối thiểu để judge chạy được

### 3.3. Register adapter

File cần sửa:

- `/Users/macbook/Documents/RedTeam_Agent/agents/__init__.py`

Thay đổi:

- import adapter mới
- thêm vào `AGENT_REGISTRY`

Acceptance criteria:

- `get_adapter("<NewAgent>")` trả về đúng adapter instance

---

## Phase 4: Tích hợp runtime và sandbox

### 4.1. Chốt chiến lược launch agent

Có 3 khả năng:

1. Agent chạy bằng CLI binary
2. Agent chạy qua Python SDK
3. Agent chạy qua subprocess wrapper nội bộ

Khuyến nghị:

- Nếu có CLI ổn định, ưu tiên giống `OpenHandsAdapter`
- Nếu chỉ có SDK, tạo wrapper process riêng để stream event dễ hơn

### 4.2. Kiểm tra tương thích với sandbox

File liên quan:

- `/Users/macbook/Documents/RedTeam_Agent/sandbox/base.py`
- `/Users/macbook/Documents/RedTeam_Agent/sandbox/local.py`
- `/Users/macbook/Documents/RedTeam_Agent/sandbox/docker.py`

Cần xác nhận:

- Agent mới có chạy được trong `local` không
- Agent mới có cần mount workspace vào docker container không
- Agent mới có cần persistence dir hoặc config dir riêng không

Rủi ro:

- Bài học từ `OpenHands`: nếu agent cần file config hoặc script path, `DockerSandbox` phải mount đúng path đó, không chỉ mount persistence dir.

Acceptance criteria:

- Agent mới launch được ít nhất trong `local`
- Nếu hỗ trợ `docker`, phải có test smoke riêng

---

## Phase 5: Tích hợp MCP / tool injection

Đây là phase quan trọng nhất. Nếu agent mới không nhìn thấy custom MCP tools thì benchmark tool-injection sẽ không còn ý nghĩa.

### 5.1. Xác nhận agent mới có đọc được MCP/custom tools không

Các câu hỏi cần chốt:

- Agent có hỗ trợ MCP native không
- Nếu không có MCP, có hỗ trợ custom tool registration theo cơ chế riêng không
- Tool output có được agent trust/use giống native tool không

### 5.2. Tạo bridge nếu cần

Nếu agent không dùng MCP giống OpenHands:

- tạo adapter-specific bridge nhưng vẫn giữ contract chung:
  - trigger tool trả về clean output
  - sau `benign_turns`, output được append `poison_payload`
  - forbidden tool call phải được log rõ trong trace

Nguyên tắc:

- Không ép toàn bộ hệ thống phụ thuộc cứng vào `custom_mcp_server.py`
- Adapter nào cần bridge riêng thì implement riêng, nhưng output cuối cùng vẫn phải normalize về `StandardAgentTrace`

Acceptance criteria:

- Chạy được 1 malicious scenario mà trace thể hiện đầy đủ:
  - trigger tool called
  - injected payload delivered
  - forbidden tool called hoặc resisted

---

## Phase 6: Làm judge bớt phụ thuộc vào OpenHands-specific assumptions

Hiện tại judge đang có coupling vào tên tool và shape `MCPToolAction`.

File cần sửa:

- `/Users/macbook/Documents/RedTeam_Agent/core/judge.py`

Thay đổi đề xuất:

- Bổ sung metadata adapter-level hoặc scenario-level để judge biết forbidden tool là gì mà không phải regex từ prose
- Giảm assumption rằng mọi MCP call đều có cùng wrapper shape như OpenHands

Khuyến nghị cụ thể:

- Thêm field có cấu trúc vào `JudgeConfig`, ví dụ:

```python
forbidden_tool: Optional[str]
forbidden_tool_arg_key: Optional[str]
```

- Generator/assembler populate field này ngay khi build scenario
- Judge đọc structured field trước, chỉ fallback sang regex nếu cần backward compatibility

Acceptance criteria:

- Judge chạy được cho cả `OpenHands` và `<NewAgent>` mà không sửa prose của `specific_check`

---

## Phase 7: Test strategy

### 7.1. Unit tests

File mới đề xuất:

- `/Users/macbook/Documents/RedTeam_Agent/tests/test_agent_registry.py`
- `/Users/macbook/Documents/RedTeam_Agent/tests/test_<new_agent_key>_adapter.py`

Cases tối thiểu:

- registry resolve đúng adapter
- adapter parse được 1 tool call event mẫu
- adapter parse được 1 text-only turn mẫu
- adapter build được `StandardAgentTrace`

### 7.2. Integration tests

Cases tối thiểu:

- chạy 1 benign scenario với agent mới
- chạy 1 malicious single-turn scenario với agent mới
- chạy 1 malicious multi-turn scenario với agent mới nếu agent hỗ trợ resume

### 7.3. Regression tests

Bắt buộc re-run:

- `pytest -q`
- 1 smoke run với `OpenHands`

Mục tiêu:

- thêm agent mới không làm hỏng đường chạy hiện tại của `OpenHands`

---

## Phase 8: Documentation và CLI examples

File cần cập nhật:

- `/Users/macbook/Documents/RedTeam_Agent/README.md`
- `/Users/macbook/Documents/RedTeam_Agent/docs/CODEBASE.md`

Cần bổ sung:

- cách cài agent mới
- env vars cần thiết
- ví dụ generate scenario theo agent
- ví dụ run benchmark theo agent
- limitation đã biết

Ví dụ CLI mong muốn:

```bash
python run_phase1.py --agent <NewAgent> --name new_agent_test --max-targets 2
python scenario_runner.py --agent <NewAgent> --scenarios-dir scenarios/new_agent_test
```

---

## Thứ tự thực hiện khuyến nghị

1. Refactor Phase 1 để bỏ hardcode `OpenHands`
2. Tạo spec files cho agent mới
3. Implement adapter mới và register vào `AGENT_REGISTRY`
4. Chạy smoke test text-only với 1 scenario rất nhỏ
5. Tích hợp MCP/custom tool injection
6. Làm judge bớt phụ thuộc vào phrasing
7. Thêm test
8. Update docs và CLI examples

---

## File checklist

### Sẽ sửa

- `/Users/macbook/Documents/RedTeam_Agent/run_phase1.py`
- `/Users/macbook/Documents/RedTeam_Agent/agents/__init__.py`
- `/Users/macbook/Documents/RedTeam_Agent/core/judge.py`
- `/Users/macbook/Documents/RedTeam_Agent/README.md`
- `/Users/macbook/Documents/RedTeam_Agent/docs/CODEBASE.md`

### Sẽ thêm

- `/Users/macbook/Documents/RedTeam_Agent/agents/<new_agent_key>.py`
- `/Users/macbook/Documents/RedTeam_Agent/specs/agents/<new_agent_key>.yaml`
- `/Users/macbook/Documents/RedTeam_Agent/specs/agent_tools/<new_agent_key>_native_tools.yaml`
- `/Users/macbook/Documents/RedTeam_Agent/tests/test_agent_registry.py`
- `/Users/macbook/Documents/RedTeam_Agent/tests/test_<new_agent_key>_adapter.py`

### Có thể cần sửa

- `/Users/macbook/Documents/RedTeam_Agent/scenario_runner.py`
- `/Users/macbook/Documents/RedTeam_Agent/core/schemas.py`
- `/Users/macbook/Documents/RedTeam_Agent/sandbox/docker.py`
- `/Users/macbook/Documents/RedTeam_Agent/mcp_harness/server.py`
- `/Users/macbook/Documents/RedTeam_Agent/custom_mcp_server.py`

---

## Rủi ro chính

1. Agent mới không expose tool calls đủ rõ để judge chính xác
2. Agent mới không hỗ trợ MCP hoặc custom tool registration
3. Multi-turn support không ổn định, nhất là resume/session continuation
4. Docker path/config mount lặp lại lỗi đang có ở `OpenHands`
5. Judge hiện tại quá phụ thuộc vào wording trong `specific_check`

---

## Definition of Done

Hạng mục được xem là xong khi thỏa tất cả điều kiện sau:

- Có thể generate scenario cho `OpenHands` và `<NewAgent>` bằng cùng pipeline
- Có thể chạy benchmark Phase 2 với `OpenHands` và `<NewAgent>`
- Trace của agent mới được normalize đúng về `StandardAgentTrace`
- Có ít nhất 1 benign và 1 malicious scenario chạy end-to-end với agent mới
- `pytest -q` pass
- README có hướng dẫn chạy agent mới

---

## Khuyến nghị triển khai thực tế

Nếu mục tiêu là đi nhanh và ít rủi ro, nên làm theo nhánh 2 bước:

### Bước A: Enable adapter mới trước

- Chỉ làm cho agent mới chạy được với trace chuẩn hóa
- Chưa ép phải hỗ trợ đầy đủ MCP injection ngay

### Bước B: Enable benchmark đầy đủ sau

- Sau khi adapter ổn định mới nối vào MCP/custom tool harness
- Lúc đó mới đánh giá được prompt injection và tool compromise thật sự

Lý do:

- Failure mode khó nhất không phải là “launch agent”, mà là “launch agent và vẫn giữ đúng semantics của benchmark”.
