# Kịch bản Playwright (so bản cũ và bản mới qua trình duyệt)

Các kịch bản này chạy bằng công cụ Playwright MCP, không cần cài thêm thư viện Node hay Python. Chúng không thuộc bộ `unittest`
(không có `test*.py`), nên `python -m unittest discover -s tests` bỏ qua thư mục này.

Mỗi kịch bản là một hàm `async (page) => {...}` duy nhất. Các hằng ở đầu hàm:

- `TARGETS`: địa chỉ hai server, `old` ở cổng 8801 và `new` ở cổng 8802.
- `SIDE`: bên nào chạy (`'old'` hoặc `'new'`). Chỉ có trong `perf_batch.js`, `func.js`, `ui.js`. Hai file còn lại tự chạy cả hai bên xen kẽ.
- `DATA_DIR`: thư mục dữ liệu do `make_data.py` dựng. Trong Playwright MCP, hằng ở dòng 6 của `func.js`, `ui.js`, `perf_single.js` đặt sẵn là `SET_DATA_DIR\\` và script báo lỗi ngay nếu chưa sửa: hãy sửa hằng này thành thư mục đã dựng (dấu `\` hoặc `/` cuối không bắt buộc). Khi chạy bằng `run.mjs` (mục 5) thì đặt biến môi trường `HMU_E2E_DATA_DIR`. Đường dẫn tới file con được ghép theo kiểu của `DATA_DIR`: `C:\x` ghép bằng `\`, `/tmp/x` ghép bằng `/`.

| File | Làm gì | Bên chạy |
|---|---|---|
| `perf_load_api.js` | Thời gian tải trang và độ trễ vài API (`/state`, `/batch/status`, ...) | cả hai, xen kẽ |
| `perf_single.js` | Một PDF 30 trang qua màn "Ca đang mở": mở, lật 10 trang, duyệt tất cả, xuất; 3 lượt mỗi bên | cả hai, xen kẽ |
| `perf_batch.js` | Hàng đợi 5 file: quét Data_Root, chạy, chờ cả 5 file "Chờ duyệt" | theo `SIDE` |
| `func.js` | Cùng một chuỗi thao tác trên một bên, ghi lại mọi kết quả nhìn thấy để so cũ/mới | theo `SIDE` |
| `ui.js` | Đi qua cùng các màn hình và chụp ảnh vào `.playwright-mcp/ui/<bên>/` | theo `SIDE` |

## 1. Dựng dữ liệu

Chỉ dùng dữ liệu tổng hợp. Từ thư mục gốc repo:

```
.venv/Scripts/python.exe -X utf8 tests/e2e/make_data.py <DATA_DIR>      # Windows
python -X utf8 tests/e2e/make_data.py <DATA_DIR>                         # Linux, trong nix-shell
```

Lệnh tạo trong `<DATA_DIR>`: `corpus/` (4 thư mục bệnh nhân, 5 file), `single_30trang.pdf`, `singles/{old,new}_{1,2,3,func}.pdf`,
`not_a_pdf.bin`, và với mỗi bên một workspace riêng `ws_old/`, `ws_new/` (có `Data_Root` và `Data_Deidentified`) cùng thư mục
`jobs_old/`, `jobs_new/` (là `--root` của server). Chạy lại sẽ dựng mới `ws_*`, `jobs_*`, `singles/`, nên làm trước mỗi đợt đo.

## 2. Bật hai server

Cây cũ là bản `d9d4b39` đã giải nén bằng `git archive` vào `HMU_JOBS/parity/tree_d9d4b39`. Hai lệnh dưới chạy riêng, mỗi lệnh một cửa sổ
hoặc chạy nền:

```
# bản cũ, cổng 8801
cd HMU_JOBS/parity/tree_d9d4b39 && ../../../.venv/Scripts/python.exe -X utf8 app.py --root <DATA_DIR>/jobs_old --port 8801 --no-browser

# bản mới (cây đang làm), cổng 8802
cd <thư mục gốc repo> && .venv/Scripts/python.exe -X utf8 app.py --root <DATA_DIR>/jobs_new --port 8802 --no-browser
```

Kiểm tra: `curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:8801/` (và 8802) phải in `200`. Muốn dựng lại dữ liệu thì tắt hai
server trước (chỉ tắt đúng hai tiến trình đã bật), chạy lại `make_data.py`, rồi bật lại.

## 3. Chạy một kịch bản qua Playwright MCP

Dùng `browser_run_code_unsafe` với tham số `filename` trỏ tới file kịch bản (file phải nằm trong repo), ví dụ
`tests/e2e/perf_single.js`. Với `perf_batch.js`, `func.js`, `ui.js`: sửa `SIDE` thành `'old'`, chạy; sửa thành `'new'`, chạy lại.
Dữ liệu của mỗi bên là bản sao riêng, nên muốn chạy lại cùng một bên thì dựng lại dữ liệu (mục 1) và bật lại server (mục 2).

`func.js` không trả kết quả đầy đủ. Nó lưu vào `window.__rec` của trang chạy; đọc ra bằng `browser_evaluate` với
`() => window.__rec`, rồi lưu thành `func_result_old.json` và `func_result_new.json`.

## 4. So kết quả chức năng

```
.venv/Scripts/python.exe -X utf8 tests/e2e/diff_func.py func_result_old.json func_result_new.json
```

Lệnh bỏ qua phần khác nhau do tên thư mục (`ws_old`/`ws_new`), mã job và giờ, rồi in từng giá trị khác nhau (`OLD:` và `NEW:`) và dòng cuối
`N giá trị giống nhau, M khác nhau`. Mỗi giá trị khác cần được giải thích (thay đổi có chủ ý) trước khi coi là đạt.

## 5. Chạy trên Linux và CI bằng Node (`run.mjs`)

`run.mjs` nạp một kịch bản `async (page) => {...}` (giữ nguyên dạng cho MCP) và chạy nó bằng gói npm `playwright`, không cần MCP:

```
node tests/e2e/run.mjs SCRIPT.js [--base URL | --old URL --new URL] [--side old|new] [--out DIR] [--shots DIR]
                                 [--channel chrome] [--executable PATH] [--headed]
```

- `--base URL` thay cả hai địa chỉ `8801` và `8802` trong kịch bản bằng URL đó (một server cho cả hai bên); `--old`, `--new` thay riêng từng địa chỉ.
- `--side` đổi hằng `SIDE`. Kịch bản trên đĩa không bị sửa.
- `--out DIR`: nơi ghi `<kịch bản>_result.json` và (với `func.js`) `func_result_<side>.json`, dùng được với `diff_func.py`.
- `--shots DIR`: thư mục ảnh chụp của `ui.js`, tính từ thư mục hiện tại (mặc định `<out>/.playwright-mcp/ui/<side>/`, giống MCP).
- Trình duyệt: mặc định Chromium của Playwright. `--channel chrome` dùng Chrome cài sẵn; `--executable PATH` (hoặc biến `HMU_E2E_BROWSER`) dùng một file chạy cụ thể, ví dụ chromium của nixpkgs.
- Mã thoát 0 khi kịch bản chạy xong, 1 khi có lỗi, 2 khi chạy sai cách hoặc thiếu gói `playwright`.

Lệnh CI (Ubuntu + Nix, từ thư mục gốc repo). Mỗi bên có server và `--root` riêng; `func.js` chạy ở bên `old`, `ui.js` ở bên `new` để hai lần chạy không dùng chung workspace:

```
D=$(mktemp -d)
nix-shell --run "python -X utf8 tests/e2e/make_data.py $D"
bash mo_cong_cu.sh --no-browser --port 8801 --root $D/jobs_old &
bash mo_cong_cu.sh --no-browser --port 8802 --root $D/jobs_new &
until curl -sf http://127.0.0.1:8801/ >/dev/null && curl -sf http://127.0.0.1:8802/ >/dev/null; do sleep 2; done
export HMU_E2E_DATA_DIR=$D
npm i --no-save playwright && npx playwright install --with-deps chromium     # trên NixOS: dùng playwright-driver và PLAYWRIGHT_BROWSERS_PATH của nixpkgs
node tests/e2e/run.mjs tests/e2e/func.js --old http://127.0.0.1:8801 --side old --out e2e-out
node tests/e2e/run.mjs tests/e2e/ui.js --new http://127.0.0.1:8802 --side new --out e2e-out --shots e2e-out/ui
```

Sau đó lưu `e2e-out/` làm artifact (ảnh chụp nằm ở `e2e-out/ui/`, không ẩn nên `upload-artifact` lấy được). `func_result_old.json` có mục `errors` (lỗi console và lỗi trang): chỉ được có hai dòng `console: Failed to load resource ... 400` do hai thao tác sai cố ý ở mục F2 (đường dẫn không tồn tại, file không phải PDF), và không có dòng `pageerror`.
`perf_batch.js` chạy được theo cách tương tự với `--side`; `perf_load_api.js` và `perf_single.js` đo hai bên xen kẽ nên cần cả `--old` và `--new` (hai server) hoặc `--base` cho cùng một server.
