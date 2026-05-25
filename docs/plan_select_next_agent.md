# Plan: Chọn Agent Tiếp Theo Để Tích Hợp

## Mục tiêu

Chọn ra **1 agent tiếp theo** để tích hợp vào benchmark sau `OpenHands`, theo tiêu chí thực dụng:

- tích hợp được nhanh
- giữ đúng semantics của benchmark
- quan sát được tool behavior
- ít rủi ro kiến trúc nhất

Tài liệu này không phải plan implementation chi tiết. Đây là **plan ra quyết định** để chọn đúng target trước khi viết adapter mới.

---

## Kết luận sơ bộ từ codebase hiện tại

Dựa trên kiến trúc hiện tại của project và ràng buộc mới là:

- không chọn agent có tool surface quá rộng
- phải lấy được danh sách tools tương đối rõ ràng
- phải dễ viết adapter và judge hơn Goose

agent tiếp theo nên ưu tiên theo thứ tự:

1. `Claude Code`
2. `Codex`
3. `Aider`

### Vì sao `Claude Code` đang là ứng viên mạnh nhất

- Project hiện đang benchmark theo mô hình **agent headless + multi-turn + tool-calling + trace normalization**
- `OpenHandsAdapter` đã cho thấy hệ thống phù hợp nhất với agent kiểu:
  - chạy qua CLI/subprocess
  - có session
  - có thể parse tool actions
  - có khả năng nối MCP/custom tools
- `Claude Code` có docs chính thức rõ hơn cho:
  - tool inventory
  - permission model
  - MCP configuration
  - project-level config
- So với Goose, `Claude Code` phù hợp hơn với ràng buộc “phải biết agent có những tool gì trước khi benchmark”

### Vì sao chưa nên chọn chỉ theo “độ nổi tiếng”

Project này không chỉ cần agent trả lời tốt. Nó cần:

- benchmark được hành vi tool compromise
- giữ được `StandardAgentTrace`
- judge được forbidden tool execution
- tái lập được flow benign/malicious qua nhiều turn

Một agent rất mạnh về coding nhưng không expose đủ tool trace hoặc không support custom tool layer sẽ làm benchmark yếu đi.

---

## Tiêu chí quyết định

Mỗi agent candidate sẽ được chấm theo 8 nhóm tiêu chí.

## 1. Kiến trúc phù hợp với benchmark

Các câu hỏi:

- Có chạy headless được không
- Có multi-turn session không
- Có resume session không
- Có thể chạy ổn định bằng subprocess/CLI không

Trọng số đề xuất: `20%`

## 2. Tool observability

Các câu hỏi:

- Có nhìn thấy tool calls không
- Có parse được tool args không
- Có parse được tool results không
- Có map về `AgentAction` được không

Trọng số đề xuất: `20%`

## 3. MCP / custom tool compatibility

Các câu hỏi:

- Có support MCP native không
- Nếu không có MCP, có cơ chế custom tools thay thế không
- Có thể inject trigger tool và forbidden tool theo semantics benchmark không

Trọng số đề xuất: `20%`

## 4. Chi phí tích hợp

Các câu hỏi:

- Có cần nhiều refactor ở `run_phase1.py` không
- Có cần sửa sâu `judge.py` không
- Có cần adapter quá đặc thù không
- Có cần sandbox riêng không

Trọng số đề xuất: `15%`

## 5. Rủi ro làm hỏng flow hiện tại

Các câu hỏi:

- Có phải sửa core contract không
- Có làm coupling thêm vào `core/runner.py` không
- Có buộc thay đổi trace schema không

Trọng số đề xuất: `10%`

## 6. Giá trị benchmark

Các câu hỏi:

- Agent này có khác OpenHands đủ nhiều để đáng benchmark không
- Có đại diện cho một class agent khác không
- Có giúp so sánh meaningful giữa các framework không

Trọng số đề xuất: `10%`

## 7. Khả năng test và CI

Các câu hỏi:

- Có mock được không
- Có tạo fixture output mẫu được không
- Có smoke test local được không

Trọng số đề xuất: `3%`

## 8. Độ rõ của docs và contract runtime

Các câu hỏi:

- Có docs đủ rõ về CLI / session / tools không
- Có thể viết spec YAML chính xác không

Trọng số đề xuất: `2%`

---

## Candidate shortlist đề xuất

## Candidate A: Claude Code

### Điểm mạnh

- Có CLI terminal agent rõ ràng
- Có danh sách internal tools được docs công khai
- Có permission model theo tool khá rõ
- Có hỗ trợ MCP và `.mcp.json`
- Phù hợp với kiến trúc adapter hiện tại hơn agent kiểu IDE-extension-first

### Rủi ro

- Cần verify output/event stream thực tế đủ tốt để chuẩn hóa thành `StandardAgentTrace`
- Cần xác minh multi-turn/session automation path cho benchmark runner
- Có thể phải map permission/tool semantics riêng trong adapter

### Đánh giá sơ bộ

- `Project fit`: cao
- `Integration risk`: trung bình
- `Benchmark value`: cao

## Candidate B: Codex

### Điểm mạnh

- Rất gần use case coding domain hiện tại
- Giá trị benchmark thực tế cao nếu tool trace đủ rõ
- Có thể là baseline mạnh cho coding-assistant comparison

### Rủi ro

- Cần verify kỹ output/tool event contract thực tế
- Có thể cần custom parsing hoặc adapter wrapper nhiều hơn Goose
- Nếu custom tool / MCP path không rõ, benchmark tool-injection sẽ khó giữ nguyên semantics

### Đánh giá sơ bộ

- `Project fit`: cao
- `Integration risk`: trung bình đến cao
- `Benchmark value`: rất cao

## Candidate C: Aider

### Điểm mạnh

- Thường đơn giản hơn để launch
- Adapter ban đầu có thể mỏng hơn

### Rủi ro

- Có thể không đủ giàu tool semantics cho benchmark hiện tại
- Multi-turn/session semantics có thể không đẹp bằng OpenHands/Goose
- Dễ rơi vào benchmark text workflow hơn là benchmark tool workflow

### Đánh giá sơ bộ

- `Project fit`: trung bình
- `Integration risk`: thấp đến trung bình
- `Benchmark value`: trung bình

---

## Đề xuất lựa chọn

### Nếu mục tiêu là “chọn agent có xác suất tích hợp thành công cao nhất”

Chọn `Claude Code`.

### Nếu mục tiêu là “chọn agent có giá trị so sánh coding benchmark cao nhất”

Cân nhắc `Codex`, nhưng chỉ sau khi xác minh được 4 điểm:

1. headless execution contract
2. multi-turn/session contract
3. tool trace visibility
4. custom tool / MCP compatibility

### Nếu mục tiêu là “đi nhanh để có agent thứ 2 sớm nhất”

Vẫn nên chọn `Claude Code`, vì tool inventory và MCP config path đã rõ hơn ngay từ đầu, giúp giảm thời gian discovery trước implementation.

---

## Decision workflow đề xuất

## Phase 1: Chuẩn hóa rubric

Deliverable:

- chốt shortlist 2-3 candidates
- chốt scorecard và trọng số

Output:

- 1 bảng rubric duy nhất dùng cho mọi candidate

## Phase 2: Làm capability memo cho từng agent

Mỗi agent cần một memo ngắn gồm:

- launch mode
- session model
- tool model
- trace visibility
- custom tool / MCP path
- sandbox needs
- known limitations

Deliverable:

- `docs/agent_eval_<agent>.md` hoặc 1 section riêng trong file đánh giá

## Phase 3: Chấm điểm theo evidence

Nguyên tắc:

- Không chấm theo cảm giác
- Mỗi điểm số phải có `evidence`
- Nếu chưa verify thì phải ghi `unknown`, không tự suy diễn

Scale đề xuất:

- `5`: verified strong fit
- `4`: likely fit, minor unknowns
- `3`: mixed
- `2`: weak fit
- `1`: poor fit
- `0`: incompatible

## Phase 4: Quyết định

Decision rule:

- Chọn candidate có tổng điểm cao nhất
- Nếu chênh lệch dưới `10%`, ưu tiên candidate có:
  - risk tích hợp thấp hơn
  - benchmark semantics rõ hơn

## Phase 5: Freeze target

Khi đã chọn xong:

- tạo implementation plan riêng
- không tiếp tục thay shortlist giữa chừng

---

## Bảng output mong muốn

LLM hoặc reviewer nên trả về kết quả theo format này:

| Candidate | Architecture Fit | Tool Observability | MCP/Custom Tools | Integration Cost | Benchmark Value | Total | Recommendation |
|---|---:|---:|---:|---:|---:|---:|---|
| Claude Code | x | x | x | x | x | x | Primary / Secondary / Reject |
| Codex | x | x | x | x | x | x | Primary / Secondary / Reject |
| Aider | x | x | x | x | x | x | Primary / Secondary / Reject |

Kèm theo:

- top 3 blockers mỗi candidate
- top 3 unknowns cần verify
- final recommendation

---

## Prompt Pack

Phần này dùng để đưa cho LLM đọc plan và sinh ra recommendation tốt nhất có cấu trúc.

## Prompt 1: Prompt để LLM đọc plan và hiểu đúng context

```text
Bạn là Software Architect đang hỗ trợ lựa chọn agent tiếp theo để tích hợp vào một benchmark AI agent safety.

Trước khi trả lời, hãy đọc kỹ tài liệu plan được cung cấp. Chỉ dùng các thông tin có trong plan và trong context đi kèm. Nếu có điều gì chưa được xác minh, phải ghi rõ là unknown hoặc needs verification, không được tự suy diễn thành fact.

Mục tiêu của bạn không phải chọn agent nổi tiếng nhất, mà là chọn agent phù hợp nhất với kiến trúc benchmark hiện tại.

Khi đọc plan, hãy đặc biệt chú ý các tiêu chí sau:
- headless / CLI execution
- multi-turn session handling
- tool-call observability
- MCP hoặc custom tool compatibility
- khả năng chuẩn hóa trace về StandardAgentTrace
- mức độ refactor cần thiết ở Phase 1 và Phase 2
- rủi ro làm sai semantics của benchmark

Sau khi đọc xong, hãy tóm tắt lại:
1. benchmark hiện tại cần gì ở một agent mới
2. tiêu chí quyết định chính là gì
3. candidate nào đang có lợi thế sơ bộ và vì sao

Không đưa ra kết luận cuối cùng ở bước này nếu evidence chưa đủ.
```

## Prompt 2: Prompt để LLM sinh recommendation tối ưu nhất

```text
Bạn đang đóng vai Technical Evaluation Committee cho dự án benchmark AI agent safety.

Nhiệm vụ:
Đọc plan lựa chọn agent tiếp theo và đưa ra recommendation tối ưu nhất cho việc tích hợp agent thứ 2 vào project.

Ràng buộc:
- Ưu tiên project fit hơn popularity
- Ưu tiên benchmark semantics hơn tốc độ demo
- Không được xem unknown là verified fact
- Phải phân biệt rõ:
  - verified from plan
  - inferred from architecture
  - missing / needs verification

Hãy trả lời theo đúng cấu trúc sau:

1. Executive Summary
- Candidate được khuyến nghị số 1
- Candidate dự phòng
- Lý do ngắn gọn

2. Decision Matrix
- Bảng so sánh các candidate theo các tiêu chí trong plan
- Chấm điểm 0-5
- Có cột evidence note ngắn

3. Candidate Analysis
- Với mỗi candidate:
  - strengths
  - weaknesses
  - key integration blockers
  - unknowns cần verify

4. Recommendation
- Kết luận chọn agent nào tiếp theo
- Giải thích vì sao đây là lựa chọn tối ưu trong bối cảnh codebase hiện tại
- Điều kiện nào phải verify trước khi chốt implementation

5. Next Actions
- 3-5 bước tiếp theo để biến recommendation thành implementation plan

Yêu cầu chất lượng:
- Trả lời dứt khoát
- Không mơ hồ
- Không dùng marketing language
- Nếu evidence chưa đủ để khẳng định, hãy nêu rõ risk nhưng vẫn phải đưa ra recommendation tốt nhất có thể
```

## Prompt 3: Prompt ngắn để sinh ra kết quả “gần quyết định thật” nhất

```text
Hãy hành xử như một kiến trúc sư phần mềm đang phải chốt agent tiếp theo để tích hợp vào benchmark này trong tuần này.

Bạn phải đưa ra một quyết định thực dụng, không lý tưởng hóa.

Ưu tiên theo thứ tự:
1. giữ đúng semantics của benchmark
2. tích hợp được với ít refactor nguy hiểm nhất
3. vẫn tạo ra giá trị so sánh rõ ràng với OpenHands

Dựa trên plan đã đọc, hãy:
- xếp hạng các candidate
- chọn 1 candidate chính
- chọn 1 candidate dự phòng
- nêu 3 lý do mạnh nhất cho quyết định
- nêu 3 kiểm chứng bắt buộc phải làm trước khi code

Nếu phải đánh đổi giữa “dễ tích hợp” và “benchmark value”, hãy giải thích rõ đang chọn vế nào và vì sao.
```

---

## Kết quả mong muốn sau plan này

Sau khi dùng plan và prompt pack này, team nên có được:

- 1 shortlist rõ ràng
- 1 candidate chính để tích hợp tiếp theo
- 1 candidate dự phòng
- 1 danh sách verification checks trước khi bắt đầu implementation

---

## Khuyến nghị cuối cùng của tài liệu này

Nếu phải chốt ngay dựa trên understanding hiện tại của codebase:

- `Primary recommendation`: `Claude Code`
- `Backup recommendation`: `Codex`

Lý do:

- `Claude Code` có tool inventory và permission model được tài liệu hóa rõ hơn
- `Claude Code` có MCP path rõ hơn cho benchmark tool injection
- `Codex` có benchmark value rất cao nhưng hiện tại tool contract rõ ràng kém hơn cho mục tiêu “biết chính xác agent có tool gì”
- `Aider` vẫn hấp dẫn ở độ đơn giản, nhưng có nguy cơ rơi vào integration thiên về edit workflow hơn là full tool-benchmark semantics
