# Báo cáo chặng 1 — Stellar Hacks: Full Orbit (Agent Guardrail & Payment Monitor)

Thời điểm: 18/12/2026, 23:40–23:55 ICT. Chi phí thật: 0 USD. Không dùng khóa/ví tiền thật của Li. Chưa đăng ký, chưa nộp, chưa tạo kho mã công khai.

## 1. Tóm tắt ngắn gọn
- Đã xác minh quy chế trên trang gốc DoraHacks. Hạn nộp 29/12/2026 20:00 UTC = **03:00 ICT 30/12/2026**.
- Đã dựng hợp đồng Soroban "Agent Guardrail" (Rust, soroban-sdk 30.1.0), **20/20 kiểm thử đơn vị đạt**, đã triển khai lên Stellar Testnet và chạy giao dịch thật.
- Đã dựng bảng theo dõi web đọc trực tiếp trạng thái hợp đồng, sự kiện trên chuỗi và Horizon Testnet; đã chụp màn hình kiểm chứng.

## 2. Quy chế đã xác minh (nguồn: /detail, /rules, /ideas)
- Nhà tài trợ: Stellar Development Foundation. Không bắt buộc chủ đề hay công nghệ.
- Điều kiện: từ 18 tuổi; loại Cuba, Iran, Bắc Triều Tiên, Syria, vùng Nga kiểm soát ở Ukraine và vùng bị Mỹ cấm vận toàn diện. Việt Nam không bị loại.
- Bắt buộc khi nộp:
  1. Kho mã nguồn công khai (GitHub/GitLab/Bitbucket) kèm README rõ: làm gì, cho ai, cách chạy; phần chưa xong hoặc giả lập phải ghi rõ.
  2. Sản phẩm chạy trên Stellar testnet hoặc mainnet, kèm mã hợp đồng hoặc vài mã giao dịch để giám khảo kiểm.
  3. Hướng dẫn chạy rõ (mục "How to run" hoặc AGENTS.md, biến môi trường không chứa bí mật, một lệnh khởi động demo) hoặc liên kết chạy trực tuyến.
- **Video demo: KHÔNG bắt buộc** (ghi rõ ở cả trang chi tiết và điều 4 của luật).
- Chỉ tính phần làm trong thời gian thi; bản kho mã tại thời điểm hạn là bản được chấm. Mỗi dự án chỉ được một giải.
- Chấm /100: Sản phẩm chạy được 30 · Sáng tạo 25 · Phù hợp thị trường 25 · Chất lượng mã 20. Điều giám khảo không kiểm chứng được coi như chưa làm. Bằng điểm thì xét điểm "sản phẩm chạy được". Gian lận (bằng chứng trên chuỗi giả hoặc mượn, nhiều tài khoản) bị loại. Nếu dưới 10 bài hợp lệ thì giải còn dư không trao.
- Giải (USD, trả bằng XLM theo tỷ giá ngày gửi): 3.000 / 2.000 / 1.250 / 1.000 / 750; hạng 6–10 mỗi giải 400.
- Nhận thưởng: gửi vào tài khoản Stellar người thắng kiểm soát; nếu dùng địa chỉ nạp sàn **phải kèm memo đúng**; ban tổ chức có thể gửi khoản thử nhỏ trước. Xác minh qua Didit: giấy tờ có ảnh + **selfie trực tiếp**, sàng lọc trừng phạt, trong **14 ngày** kể từ khi được báo; có thể yêu cầu W-8BEN. Trả thường trong vài ngày, bình thường trong 30 ngày.
- Trang ý tưởng, mức "Medium": "Agent wallet with real limits" (ví thông minh cho tác nhân chi qua x402/MPP trong hạn mức ngày và chỉ tới người bán được duyệt) và "Agent payments dashboard" (công cụ theo dõi công khai chưa phủ thanh toán x402/MPP trên Stellar). Cảnh báo: x402 paywall và agent registry đã xuất hiện nhiều lần, cần làm khác biệt.

## 3. OKX và XLM (chỉ đọc thông tin công khai)
- API công khai OKX: cặp XLM-USDT, XLM-USDC, XLM-EUR, XLM-TRY đang giao dịch; giá XLM-USDT 0,11731 lúc ~23:48 ICT 18/12.
- Thông báo OKX 30/01/2024 xác nhận OKX hỗ trợ nạp/rút XLM trên mạng Stellar.
- Trang theo dõi bên thứ ba bykaranteli (bản ghi 18/12/2026) ghi OKX mạng "XLM-STELLAR LUMENS": nạp mở, rút mở.
- OKX có bài hướng dẫn về tag/memo khi nạp; luật cuộc thi cũng yêu cầu memo nếu dùng địa chỉ sàn.
- **Chưa xác minh trực tiếp** trạng thái nạp XLM trong tài khoản OKX của Li (cần đăng nhập, chưa làm). Khi thắng: mở trang Nạp của OKX, chọn XLM, chép đúng địa chỉ và memo.

## 4. Môi trường máy chủ
- Ban đầu: rustc/cargo 1.85.1 (bản Debian), chưa có đích biên dịch wasm, chưa có Stellar CLI. Node 24.22.3, Python 3.13.5.
- Đã cài cục bộ trong dự án (không tốn phí): rustup + Rust 1.92.0 kèm wasm32v1-none, Stellar CLI 30.1.0 (bản dựng sẵn), stellar-sdk Python 17.0.2 trong môi trường ảo. Rust 1.91.0 bị Stellar CLI từ chối nên dùng 1.92.0.
- Kết luận: máy chủ biên dịch hợp đồng Soroban và tương tác Testnet trực tiếp được. Horizon Testnet và RPC Testnet (giao thức 30) truy cập được.

## 5. Sản phẩm chặng 1
### Hợp đồng Agent Guardrail (contracts/agent_guardrail/src/lib.rs)
- Chủ ví đặt: hạn mức ngày của cả ví, hạn mức mỗi giao dịch, chống chi dồn dập (tối đa N lần trong M giây cho mỗi tác nhân), tạm dừng khẩn cấp.
- Nhiều tác nhân, mỗi tác nhân có hạn mức ngày riêng, bật/tắt được; danh sách người nhận được duyệt.
- Tác nhân chỉ gọi được pay; chủ ví nạp/rút/đổi chính sách. Có hàm check để kiểm tra trước mà không cần ký.
- Sự kiện: paid, funded, policy_changed.
- Lưu ý trung thực: khi pay bị từ chối, giao dịch bị hoàn tác nên lần từ chối không lưu trên chuỗi; bảng theo dõi ghi các lần bị chặn vào nhật ký cục bộ.
- Kiểm thử: **20 đạt / 0 lỗi** (hạn mức ngày và đặt lại sang ngày mới, hạn mức riêng từng tác nhân, hạn mức mỗi lần, người nhận chưa duyệt/bị chặn, tác nhân lạ/bị tắt, tạm dừng, số tiền ≤ 0, chống chi dồn dập, thiếu số dư, tự trả cho hợp đồng, quyền chủ ví/tác nhân, rút tiền, sự kiện).
- Mã wasm: contracts/target/wasm32v1-none/release/agent_guardrail.wasm (14.890 byte), wasm hash c5ef97253e7581851c3479b3a9cd714329d4953a1bfe2a9a422e06d12e5a08f1.

### Triển khai Testnet
- Hợp đồng: CDT34EHSWLKQHKRD7ONCILOITYEUUHYL734RVBYQ7RNNPWIAZRDAKEZD (https://stellar.expert/explorer/testnet/contract/CDT34EHSWLKQHKRD7ONCILOITYEUUHYL734RVBYQ7RNNPWIAZRDAKEZD)
- Token: XLM thử nghiệm (native SAC) CDLZFC3SYJYDZT7K67VZ75HPJVIEUVNIXF47ZG2FB2RMQQVU2HHGCYSC
- Chính sách: hạn mức ngày ví 100 XLM, mỗi giao dịch 30 XLM, tác nhân 60 XLM/ngày, tối đa 5 lần/giờ.
- Tài khoản thử nghiệm (Friendbot cấp XLM thử nghiệm):
  - deployer GD7NXULKZVMXSGFHMAJN5AVHJWB7IEBP46YAJFIQVWN3ISKNE576JIIV
  - owner GCMPLWV7QBB7JZ2FHQZOJVZO3QDMI6PCARKLJKRLUU6MB6KMZSQ2LLMB
  - agent GAW44EDAG5JCJLLNSW44ZLJGIKGOGD6UGVOY2OQY6ABMEKM23ORASQDI
  - merchant được duyệt GCLFXPYTQL2SEFW5MLBWDZ66QWXCW2B72XB7OISZWPOLWDEG6WRJN3QE
  - người nhận chưa duyệt GC6VK4XDJQ2HDIJLLQS7CFXTEVGY73JYUZTJI6RSYIPO4XW75VZYMA5R
  - funder/nguồn đọc GDNFKDRPT2EHOFDYLUDNX4Y6GYUAIIEI3OSYWPV3W3KXZQVTPRBNRZRJ
- Giao dịch (giờ ICT 18/12):
  - Tải mã: fcff740493fafe46805c0bffd55275794ffbf9b59c5a9ac58cb51a002749bf65 (23:46)
  - Triển khai: 00b363577559953ec9a11d65edc89b6be5a9fa05090f3fe6f321554a0558f70f (23:46, sổ cái 6317750)
  - Đăng ký tác nhân: 23b969f365eb8f624bd137db409c3199a52f7573d57e806fc70494de5dadef86
  - Duyệt người nhận: 956bc78572c9fa7a8f7b92c840fda370ff7d0b6182be8d66b4d5cc95792bdb4e
  - Nạp 200 XLM: 37101a436a2612aef267577d98af004ca26829f69173afd7b1143c884df4dc39
  - Chi 25 XLM thành công: 749955a7606ec787d457f16c5b77d4fb2e862d61b93e5e937f0c3b0de49a442c
  - Chi 30 XLM thành công: 651f56868a6c9243e28be2af34e95bb803bff32261410b0374c9795b55e4a95c
  - Chi 4 XLM thành công từ nút demo trên bảng theo dõi: 960392813f5e83f29bf9b0a7c106af7b7cdd185b6815720f6cc4ef295e2286e1 (23:51)
- Bị chặn đúng (mô phỏng báo lỗi, không gửi lên chuỗi): người nhận chưa duyệt → #7; 35 XLM → #8 vượt hạn mức mỗi giao dịch; 10 XLM khi tác nhân đã dùng 55/60 → #9 vượt hạn mức ngày của tác nhân.
- Trạng thái sau cùng: số dư ví 141 XLM, đã chi hôm nay 59 XLM, còn 41 XLM, 3 lần chi thành công.
- Khóa bí mật của các tài khoản thử nghiệm nằm ở ~/.config/stellar/identity (quyền 600), ngoài thư mục dự án; không có khóa tiền thật.

### Bảng theo dõi web (server/dashboard_server.py + web/index.html)
- Chạy tại http://127.0.0.1:8787 (chỉ máy chủ nội bộ, chưa đưa lên mạng công khai).
- Hiển thị: số dư, hạn mức, đã chi/còn lại hôm nay, chính sách, tác nhân, người nhận duyệt; dòng sự kiện hợp đồng; dòng tiền XLM vào/ra ví hợp đồng; thao tác gần đây của chủ ví/tác nhân từ Horizon; kiểm tra trước một khoản chi; nhật ký bị chặn; bằng chứng giao dịch. Tự làm mới 6 giây.
- Có bộ lưu sự kiện cục bộ tăng dần vì RPC chỉ giữ khoảng 24 giờ sự kiện.
- Đã sửa lỗi thẻ đóng script bị escape khiến trang không chạy; sau sửa, trang hiển thị đủ dữ liệu (ảnh docs/bang-theo-doi-testnet.png).

## 6. Chưa làm / giới hạn
- Chưa phân loại riêng thanh toán x402 và MPP. Theo tài liệu Stellar: x402 trên Stellar dùng ủy quyền Soroban và bên trung gian (facilitator) gửi giao dịch; MPP dùng chuyển token SAC (kiểu charge) hoặc kênh thanh toán một chiều (kiểu session). Cần nhận diện theo hợp đồng/địa chỉ facilitator hoặc hợp đồng kênh.
- Chưa kết nối tác nhân thật trả tiền qua x402 từ chính hợp đồng này (hợp đồng hiện chuyển token trực tiếp cho người nhận).
- Chưa có README tiếng Anh, chưa có liên kết chạy trực tuyến, chưa tạo kho mã công khai, chưa nộp.
- Giao dịch cổ điển 1,5 XLM từ một tài khoản Friendbot mới chưa gửi được do lỗi tham số thư viện; không ảnh hưởng vì đã có nhiều giao dịch hợp đồng thật trên Testnet. Có 2 tài khoản Friendbot tạo thêm không dùng tới.
- Trạng thái nạp XLM trong tài khoản OKX của Li chưa kiểm tra trực tiếp.

## 7. Kế hoạch 2 ngày tới (trước 03:00 ICT 30/12)
1. 19–20/12: thêm nhận diện/lập chỉ mục thanh toán x402 và MPP trên Testnet (tạo ít nhất vài khoản x402 thử nghiệm để có dữ liệu thật); cho tác nhân mẫu gọi dịch vụ trả phí qua hợp đồng.
2. 21–22/12: hoàn thiện giao diện, thêm kiểm thử, viết README + AGENTS.md tiếng Anh, xuất bản công khai (chỉ khi Li đồng ý), đưa bảng theo dõi lên một địa chỉ chạy trực tuyến miễn phí nếu khả thi.
3. Trước 27/12: quay video màn hình ngắn (không bắt buộc nhưng nên có), nộp trên DoraHacks (cần tài khoản DoraHacks của Li), chừa thời gian dự phòng trước hạn.
