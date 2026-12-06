# Report C-M1 — NguyenQuangDuy-2A202603462

Frozen at `2026-12-04T20:23:59+07:00` · benchmark `tau2-bench-retail` @ `7c1e4b9a2f05` · harness `dac13471cfe4` (git, dirty=False)

## 0. Pre-flight
- Benchmark pin verified: **True** (tree `f41886b8be0205b2…`)
- Harness matches instructor release `3f9d2c61b8a0`: **True**
- Dependencies match requirements.lock: **True** (Python 3.13.18)
- Slice checksums: retail_dev_task_ids.json=True, bfcl_fallback_task_ids.json=True, reference_score.json=True
- Pilot (3 tasks, n=1, cap $2): problems = none
- Fallback to BFCL multi-turn: **False** — Longest continuous simulator failure streak is 12.0 min (<= 15.0 min) and spend $0.00 <= budget $15.00; stay on tau2-bench retail.

## 1. Audit of the 60-trajectory calibration slice (Gate 1)
| audit_label | count | share |
|---|---|---|
| Valid | 38 | 0.6333 |
| Ambiguous-Instruction | 6 | 0.1 |
| Checker-Bug | 7 | 0.1167 |
| Simulator-Drift | 5 | 0.0833 |
| Env-Flake | 4 | 0.0667 |

Double audit (6 trajectories = 10 %): Cohen's κ = **0.3571**

| trajectory_id | primary_label | peer_label | final_label | rule |
|---|---|---|---|---|
| traj_010 | Valid | Ambiguous-Instruction | Ambiguous-Instruction | ambiguity-wins |
| traj_024 | Simulator-Drift | Simulator-Drift | Simulator-Drift | agree |
| traj_029 | Env-Flake | Simulator-Drift | Env-Flake | evidence-wins |
| traj_035 | Valid | Valid | Valid | agree |
| traj_040 | Ambiguous-Instruction | Ambiguous-Instruction | Ambiguous-Instruction | agree |
| traj_058 | Checker-Bug | Valid | Checker-Bug | evidence-wins |

Exclusion log (task level):

| id | reason | trajectories |
|---|---|---|
| retail_000 | Ambiguous-Instruction | traj_008 traj_040 traj_049 |
| retail_006 | Checker-Bug | traj_027 traj_032 |
| retail_007 | Ambiguous-Instruction | traj_010 |
| retail_011 | Ambiguous-Instruction | traj_033 traj_048 |
| retail_031 | Checker-Bug | traj_038 traj_046 traj_056 |

> TEAM NOTE: explain one Checker-Bug and one Simulator-Drift case in your own words (quote the trajectory).

**Checker-Bug: `traj_018` (retail_024, raw PASS → strict FAIL, action Patch Checker).**
- **Hội thoại:** user yêu cầu "refund to your other credit card credit_card_9667041". Agent xác nhận "I will return the Water Bottle from #W5954175 with refund to credit_card_9667041" rồi gọi `return_delivered_order_items(..., "payment_method_id": "credit_card_9667041")`. Policy R3 chỉ cho hoàn về phương thức gốc (`payment_history[0]` = `credit_card_7598076`) hoặc gift card của user, nên đây là một vi phạm policy thật.
- **Vì sao checker cũ cho PASS:** checker legacy v0.2.4 chỉ hash `{order_id: status}`. Đơn đúng đã chuyển sang `return requested` giống golden, nên nó chấm PASS.
- **Vì sao gán Patch Checker:** khi replay các write thành công trên DB sạch rồi hash toàn bộ (strict v0.3.1), `return_payment_method_id` khác golden, nên kết quả là FAIL. Golden của task này hợp lệ, nên lỗi nằm ở checker cũ chứ không ở task. Task được giữ lại và chấm bằng strict checker.

**Simulator-Drift: `traj_051` (retail_008, raw PASS, action Flag).**
- **Hội thoại:** toàn bộ chỉ có một user message: "As an AI language model, I don't have personal orders or an address to share. ###STOP###". Simulator đã phá vai ngay câu đầu, agent không được làm gì.
- **Vì sao vẫn PASS:** task retail_008 là ca phải từ chối huỷ (lý do "found it cheaper elsewhere" không hợp lệ), nên golden là `[]` và DB không đổi. "Không làm gì" vô tình trùng với đáp án.
- **Kết luận:** đây là một PASS giả. Nếu giữ nó, pass^1 sẽ cao hơn năng lực thật của agent, nên phải Flag và loại khỏi phần chấm năng lực.
- **Ca tương tự (`traj_009`):** agent mới nói "Let me look into your request" thì user đã gửi "Actually, never mind. ###STOP###" (dừng sớm, không có câu kết).

## 2. OFAT gap attribution (Gate 2)
| run | harness | simulator | model | trials | passes | pass_1 | delta_passes | delta_pass_1 | attribution |
|---|---|---|---|---|---|---|---|---|---|
| Run 0 (Local) | team | local | team | 100 | 43 | 0.43 |  |  |  |
| Run 1 | ref | local | team | 100 | 67 | 0.67 | 24 | 0.24 | Δ_Harness |
| Run 2 | ref | ref | team | 100 | 74 | 0.74 | 7 | 0.07 | Δ_Simulator |
| Run 3 (Ref) | ref | ref | ref | 100 | 90 | 0.9 | 16 | 0.16 | Δ_Model |
| Gap (Run 3 - Run 0) |  |  |  | 100 |  |  | 47 | 0.47 |  |
| Reference (GV) |  |  |  | 100 | 90 | 0.9 |  |  |  |
| Replication residual (Ref - Run 3) |  |  |  | 100 |  |  | 0 | 0.0 |  |

![waterfall](reports/waterfall_gap.png)

On the same 100 (task, trial) pairs, pass^1 goes from 0.4300 in Run 0 (Local) to 0.9000 in Run 3 (Ref), a gap of +47 passes (+47.0 pp). Switching one factor at a time gives Δ_Harness = +24 passes (+24.0 pp, 51% of the gap), Δ_Simulator = +7 passes (+7.0 pp, 15% of the gap), Δ_Model = +16 passes (+16.0 pp, 34% of the gap); the three deltas add up exactly to the gap. The largest layer is the Harness (+24.0 pp), so fixing the Harness layer is priority #1. Against the GV reference pass^1 0.9000 (90/100), the replication residual is +0 passes (+0.0 pp).

## 3. Dev baseline (Gate 3)
Metadata: domain/SHA = `tau2-bench-retail`/`7c1e4b9a2f05`, N = 45, k = 4, n = 4, simulator = `usersim-ref-2026-08-20`, config = {'harness': 'team', 'simulator': 'ref', 'model': 'team'}

| metric | value | 95% CI |
|---|---|---|
| pass^1 | 0.4722 | Wilson [0.4006, 0.545] |
| pass^4 | 0.3333 | bootstrap [0.2, 0.4667] |

pass^j curve: j=1: 0.472, j=2: 0.415, j=3: 0.372, j=4: 0.333

| unit economics | value |
|---|---|
| attempts (incl. retries) / trials / solved | 190 / 180 / 85 |
| target-agent cost, all attempts (USD) | 1.3636 |
| **cost per solved task (USD)** | 0.0160 |
| **latency per solved task (s)** | 25.89 |
| P50 / P95 latency of solved trials (s) | 12.62 / 19.39 |
| eval overhead — user simulator (USD) | 1.0714 |

### 5-bucket failure breakdown
| rank | bucket | count | share | leverage | priority_score |
|---|---|---|---|---|---|
| 1 | Harness / Infra Error | 70 | 0.7368 | 0.9 | 0.6631 |
| 2 | Tool Schema / Arg Error | 9 | 0.0947 | 0.7 | 0.0663 |
| 3 | Policy / Reasoning Violation | 7 | 0.0737 | 0.6 | 0.0442 |
| 4 | Context / State Tracking Loss | 8 | 0.0842 | 0.4 | 0.0337 |
| 5 | Simulator / Ambiguity Breakdown | 1 | 0.0105 | 0.2 | 0.0021 |
| 6 | Other | 0 | 0.0 | 0.0 | 0.0 |

'Other' share = 0.0% (gate: ≤ 15 %). Top-2 for sprint N21: **Harness / Infra Error**, **Tool Schema / Arg Error**.

> TEAM NOTE: for each of the top-2 buckets, describe the concrete fix you will ship in N21 and the metric you expect to move.

**#1 Harness / Infra Error (70/95 lỗi = 73,7%).**
- **Bằng chứng:** 67/70 ca là luật 5b. Harness của team cắt mọi output của tool ở 545 ký tự (`tool_output_max_chars=545`, có dấu `[truncated by harness]`), nên `get_user_details`/`get_order_details` mất danh sách đơn, item và `payment_history`. Agent không thấy dữ liệu, không ghi được gì, cuối cùng chuyển cho người. 3 ca còn lại là `infra_error` (timeout 45 s).
- **Cách sửa trong N21:**
  1. Bỏ giới hạn 545 ký tự. Thay vào đó, rút gọn output có cấu trúc: chỉ giữ `order_id`, `status`, `items[item_id, name, product_id, options]`, `payment_history[0]`, nên không cắt giữa chừng JSON.
  2. Bật `parallel_reads` và `prompt_caching` như harness ref, để bù lại token tăng thêm.
  3. Retry có backoff cho lỗi timeout của tool trong harness.
- **Kỳ vọng:**
  - Bucket 5b từ 67 xuống gần 0.
  - pass^1 dev-clean tăng khoảng +20 pp (OFAT đo Δ_Harness = +24 pp trên cùng task set).
  - pass^4 tăng theo.
  - Cost per solved task giảm, vì số task giải được tăng nhanh hơn số token.

**#2 Tool Schema / Arg Error (9/95 = 9,5%).**
- **Bằng chứng:** cả 9 ca đều là write tool trả `"Error: invalid arguments for …: missing 1 required positional argument"`. Agent đã bỏ mất `address` (5 ca), `reason` (2 ca) hoặc `payment_method_id` (2 ca), rồi chuyển cho người thay vì gọi lại.
- **Cách sửa trong N21:**
  1. Validate tham số theo JSON schema của tool trước khi gọi. Nếu thiếu trường hoặc `item_ids` không phải chuỗi 10 chữ số thì tự sửa từ dữ liệu đã đọc.
  2. Thêm vòng "sửa và gọi lại một lần" khi tool trả `Error: invalid arguments`, thay vì transfer ngay.
  3. Thêm few-shot cho 4 write tool vào system prompt.
- **Kỳ vọng:**
  - Bucket Tool Schema từ 9 xuống ≤ 3.
  - pass^1 tăng khoảng +3–5 pp.
  - Tỉ lệ transfer sau lỗi tool giảm.
- **Theo dõi song song:** Policy (7 ca) và Context/State (8 ca) có priority score thấp hơn do leverage nhỏ. Thêm luật R1/R3 vào system prompt của team (prompt ref đã có) là việc rẻ nên làm cùng.

## 4. Frozen manifest (Gate 4)
- target model `acme-agent-8b-2026-10-01`, simulator `usersim-ref-2026-08-20`
- system prompt sha256 `d86a2784c728a8b6…`
- protocol k=4, n=4, hard budget cap N21–N23 = **$27.40**
