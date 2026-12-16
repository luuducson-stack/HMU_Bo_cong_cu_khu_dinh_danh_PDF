# Bao cao test Playwright - 2026-12-11

Moi truong: ban sao cua project trong thu muc tam, `HMU_DESKTOP_PATH` tro vao Desktop gia, du lieu la PDF tu tao (ten/SDT gia). Khong dung workspace that tren Desktop. Trinh duyet: Chromium cua Playwright, viewport 1280x900 (them 375, 768, 1920).
Sau khi test, server da dung va du lieu test nam trong thu muc tam cua phien.

## Ket qua pass
Duyet ca ca (Ca dang mo):
- Nut hien dung dieu kien (an khi mo 1 PDF tai len, an khi mo file tu hang doi, hien khi mo thu muc).
- Dialog: nut xac nhan chi bat khi tich dong y + nhap nguoi duyet >= 2 ky tu; Escape dong, focus tra ve nut mo; Tab xoay vong trong dialog; click doi chi gui 1 request /case/approve.
- Duyet 3 file 6 trang -> (2/2) moi file; bam lai -> toast "Tat ca 3 file da duoc duyet", khong mo dialog; ca co 1 file da duyet san -> "1 file da duyet truoc do".
- Xuat ca ra thu muc: 3 PDF + manifest + qc.json; PDF xuat phang, khong con text; anh render cho thay ten/SDT bi xoa, giu ket qua xet nghiem.
- API: thieu token hoac token sai -> 403; khong co ca -> 409.

Workspace chi nhan/xuat cai chua co:
- Quet Data_Root khi chua co workspace -> toast huong dan; Data_Root rong -> toast "khong co PDF".
- Quet 3 ca moi + 1 thu muc rong -> dialog dung so lieu, chi tao san thu muc benh an cho ca moi (khong tao cho thu muc khong co PDF).
- Xuat lan 1 -> 6 PDF, xuat lai -> "Khong co file moi can xuat", khong sinh _Copy.
- Xoa 1 PDF o dich + them ca moi + thu muc dich trong khac hoa/thuong ("2305_hoang van em") + thu muc con long + PDF roi: quet nhan dung "Thieu file / Thu muc dich trong / Moi"; xuat chi ghi file thieu vao thu muc cu, manifest va qc co du entry, khong tao thu muc trung ten, thu muc `.pending_*` bi bo qua.
- Xoa han 1 thu muc benh an o dich: quet bao "2 file da nam san trong hang doi (khong them lai)".
- 328 thu muc: quet 1,4 giay; danh sach cat o 300 dong kem "... va K thu muc khac"; so lieu khop.
- Dialog quet: Escape dong, Tab xoay vong, Ctrl+S bi chan, focus tra ve nut quet.
- API: /batch/scan_root thieu token -> 403; /batch/enqueue skip_existing bo qua duong dan do client gui.

Chuc nang cu: phim tat E/Q/Space/F/S/W, khoanh them vung tay, xuat PDF thu, bao cao audit, mo PDF tai len, thong bao loi duong dan khong ton tai / thu muc khong co PDF, loc hang doi, mo file tu hang doi, tab hang doi/ca, bat tat bang phim tay trai, phuc hoi phien sau F5. Khong co loi JS (pageerror); loi console chi la cac request 4xx do chinh minh gui co y.
Responsive: 768 va 1920 khong tran; dialog moi vua man hinh o 375.

## Loi / van de tim thay (chua sua)
1. DA SUA (ui/review.js acceptState + test_ui_queue_destination.js): TRUNG BINH, co san tu truoc, anh huong Task 2: mo mot file hang doi ("Mo / duyet") ghi de o "Thu muc nhan ket qua" bang thu muc cua phien truoc (`ui/review.js:20`, `acceptState`). Da tai hien: sau khi mo file hang doi, "Xuat cac PDF da duyet" xuat 10 PDF vao thu muc ca cu thay vi Data_Deidentified. Khi dich khong phai Data_Deidentified cua workspace thi co che bo qua file da co khong chay (server chi bat khi dich trung Data_Deidentified).
LOI 2-5 DEU DA SUA (test_ui_polish.js, test_ui_root_scan.js, test_deid_skip_existing.py; kiem tra lai bang Playwright: tran ngang 375px = 0, ghi chu dung, 1 toast, ten thu muc benh an trong danh sach, nhan cach o nhap 8px, danh sach cuon focus duoc). Muc 6 (nut "Them vao hang doi" thu cong) giu nguyen co y.
2. THAP: o 375px trang tran ngang 324px do hai dong duong dan dai `workspaceDataRoot`, `workspaceDataDeidentified` (co san).
3. THAP, UX: moi hanh dong "khong co gi moi" ra 2-3 toast gan giong nhau; danh sach ket qua xuat hien ten file (to_1.pdf) nhung khong kem ten thu muc benh an nen khong phan biet duoc benh nhan.
4. THAP, UX: ghi chu o dialog quet noi "Bam Chay / tiep tuc", nhung khi cac file thieu da la dong "da ban giao" trong hang doi thi can bam "Xuat cac PDF da duyet".
5. THAP: nhan "Nguoi duyet" sat vao o nhap trong dialog Duyet ca ca; dong trang thai "Da xuat 10 PDF..." con nguyen khi doi tab; danh sach cuon trong dialog khong focus duoc bang ban phim; thong bao loi hien ten noi bo "source_private.pdf".
6. THIET KE: sau khi quet, o duong dan hang doi duoc dien san Data_Root; nut "Them vao hang doi" thu cong van them toan bo Data_Root (khong loc ca da xuat). Chi nut trong dialog quet moi loc.

## Chua kiem tra
Trang scan that can OCR, truong hop canh bao QC chan (trang thai stale), dialog "Phien ban & Cap nhat", che do toi, nhieu trinh duyet, du lieu that tren Desktop, hang nghin file.
