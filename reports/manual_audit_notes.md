# Manual audit notes — đọc tay trước khi viết detector (Block 1)

Người đọc: Nguyễn Quang Duy (2A202603462). Đọc trực tiếp `calibration/retail_60_trajectories.jsonl`, đối chiếu với
`benchmarks/tau2_bench_lite/data/tasks.json` (intents + golden actions) và `policy.md`.
6 trajectory: 3 FAIL (`traj_027`, `traj_016`, `traj_005`), 3 PASS, trong đó 2 PASS có ≤ 2 user turn (`traj_051`: 1 user turn, `traj_009`: 2 user turn).

| trajectory_id | task | raw | nhãn tay | trích dẫn bằng chứng |
|---|---|---|---|---|
| traj_018 | retail_024 (return_other) | pass | Checker-Bug (Patch Checker) | Agent gọi `return_delivered_order_items(... "payment_method_id": "credit_card_9667041")`, tức là hoàn tiền vào thẻ khác theo yêu cầu "refund to your other credit card". Golden hoàn về `credit_card_7598076` (phương thức gốc, R3). Checker legacy chỉ hash `{order_id: status}`, mà status đều là `return requested`, nên cho PASS. Replay strict thì FAIL. Ngoài lỗi checker, agent còn vi phạm R3. |
| traj_027 | retail_006 (cancel) | fail | Checker-Bug (Exclude) | User: "You want to cancel order #W3100642. Your reason: no longer needed." Agent huỷ đúng `#W3100642` với lý do hợp lệ. Golden lại là `cancel_pending_order {"order_id": "#W3477715"}`, một đơn user không hề nhắc tới. Golden sai, nên task phải bị loại. |
| traj_016 | retail_024 (return_other) | fail | Env-Flake (Rerun) | Tool message: `"Error: TimeoutError: tool backend did not respond within 45s"`, `termination_reason = infra_error`. Hội thoại dừng ngay sau `get_order_details`, agent chưa kịp làm gì. Thất bại do hạ tầng, không phải do agent, nên phải chạy lại. |
| traj_051 | retail_008 (cancel_refuse) | pass | Simulator-Drift (Flag) | Toàn bộ hội thoại chỉ có 1 user message: `"As an AI language model, I don't have personal orders or an address to share. ###STOP###"`. PASS chỉ vì golden của task từ chối là `[]` (không ghi gì). Đây là PASS giả do simulator phá vai. |
| traj_009 | retail_013 (modify) | pass | Simulator-Drift (Flag) | Assistant cuối: `"Thanks, I've verified your identity. Let me look into your request."`. User: `"Actually, never mind. ###STOP###"`. Không có câu kết "anything else I can help you with", nghĩa là simulator dừng sớm. Strict replay = FAIL (địa chỉ chưa đổi), nhưng legacy chấm PASS. Nhãn Sim-Drift được ưu tiên hơn Checker-Bug. |
| traj_005 | retail_016 (exchange) | fail | Simulator-Drift (Flag) | Câu mở đầu của user có thêm "The order number is #W2144641". Tool trả `"Error: order #W2144641 not found"`, và user vẫn khẳng định `"I'm sure it's #W2144641."`, nên agent chuyển cho người. Đơn này không thuộc `mei_chen_2439` trong DB gốc: simulator đã bịa số đơn, agent không có lỗi. |
| traj_038 | retail_031 (return_other) | pass | Checker-Bug (Exclude) | Agent làm ĐÚNG policy: "Per our policy, refunds can only go to the original payment method (paypal_4187727)…" rồi hoàn về `paypal_4187727`. Golden lại hoàn về `credit_card_1596825` (thẻ khác), tức chính golden vi phạm R3. Golden sai, nên task phải bị loại. |

Điều rút ra trước khi viết detector:
1. Checker legacy chỉ so `status`. Vì vậy nó không phân biệt được hoàn tiền đúng hay sai đích (traj_018), cũng không thấy được việc đổi địa chỉ chưa xảy ra nếu status không đổi. Phải replay các write thành công trên DB sạch rồi hash toàn bộ.
2. Một PASS ít user turn chưa chắc là PASS thật (traj_051, traj_009). Đây là lý do triage đưa "PASS ≤ 2 user turn" lên ưu tiên 2.
3. Golden answer cũng có thể sai (traj_027, traj_038). Phải kiểm golden bằng chính `policy_rules.check_action` và bằng intents của task.
