# Vibe-Trading MT4 Automation

Đây là dự án tự động hoá giao dịch, tích hợp `Vibe-Trading` để phân tích tín hiệu và đánh giá thị trường, được điều khiển qua **Telegram Bot**, và sau đó xuất lệnh sang **MetaTrader 4 (MT4)**.

## Bố cục dự án (Project Structure)

```
vibe_mt4_automation/
├── core/
│   ├── config.py             # Cấu hình các biến môi trường (Telegram, MT4 ZMQ, LLM cho Vibe)
│   └── logger.py             # Cấu hình hệ thống logging để ghi nhật ký hoạt động
├── telegram_bot/
│   └── bot.py                # Xử lý giao diện người dùng Telegram, nhận lệnh/tín hiệu từ người dùng.
├── mt4_integration/
│   └── mt4_executor.py       # Cầu nối (Bridge) gửi lệnh giao dịch đến MT4 (Sử dụng ZeroMQ hoặc WebRequest).
├── vibe_engine/
│   └── analyzer.py           # Gọi/Tích hợp module `Vibe-Trading` để phân tích kỹ thuật và xử lý ngôn ngữ giao dịch tự nhiên.
├── data/
│   └── bot.log               # Thư mục chứa log lỗi và lịch sử
├── .env                      # Lưu trữ các secret key và Token (Bot Token, OpenAI, v.v...)
├── requirements.txt          # Các thư viện Python cần thiết
└── main.py                   # File chạy chính của chương trình
```

## Các bước triển khai (Deployment)

1. **Cấu hình biến môi trường**:
   - Mở file `.env` và điền `BOT_TOKEN` của Telegram Bot.
   - Điền `ADMIN_ID` (ID của bạn trên Telegram) để bot chỉ nhận lệnh từ bạn.
   - Cấu hình thông số ZeroMQ cho MT4.

2. **Cài đặt thư viện**:
   ```bash
   pip install -r requirements.txt
   ```
   *(Lưu ý: Nếu sử dụng Vibe-Trading qua pip, hãy chạy `pip install vibe-trading-ai`)*

3. **Thiết lập phía MT4**:
   - Bot đang được setup với giao thức **ZeroMQ**. Bạn cần cài đặt một EA (Expert Advisor) quản lý ZeroMQ trên terminal MT4 của mình (Ví dụ DWX ZeroMQ).
   - EA sẽ nghe tại cổng cục bộ `tcp://127.0.0.1:2828`. Khi Bot của bạn gửi lệnh mua/bán, EA này sẽ bắt lệnh và call hàm `OrderSend()` của MQL4.

4. **Chạy hệ thống**:
   ```bash
   python main.py
   ```

5. **Sử dụng**:
   - Vào telegram chat với Bot của bạn, gõ `/start`.
   - Gửi yêu cầu tín hiệu (Ví dụ: `buy XAUUSD sl 2300 tp 2400`), Bot sẽ đẩy tín hiệu cho `Vibe-Trading` phân tích. 
   - Thay vì chạy thẳng, code giả lập logic `Vibe-engine` đang nằm ở `vibe_engine/analyzer.py`. Bạn có thể thay nó thành lệnh gọi API hoặc import thư viện `vibe-trading` theo mong muốn.
   - Sau khi Vibe-Trading cho ra quyết định (Decision), Bot tự động truyền kết quả qua `MT4 Executor` để MT4 mở vị thế.
