#!/usr/bin/env bash
# Mo cong cu HMU tren NixOS. Luon chay bang: bash mo_cong_cu.sh [tham so cua app.py]
# (khong dung ./mo_cong_cu.sh: updater ghi de file nay va khong giu co thuc thi)
set -u

cd -- "$(dirname -- "${BASH_SOURCE[0]}")" || exit 1

echo "========================================================================"
echo "LUU Y: KHONG DONG CUA SO TERMINAL NAY KHI DANG DUYET BENH AN (Hay thu nho cua so xuong, dung tat)"
echo "========================================================================"

if ! command -v nix-shell >/dev/null 2>&1; then
    echo "[HMU LOI] Khong tim thay nix-shell. Cong cu can Nix (NixOS hoac Nix da cai tren may)." >&2
    exit 1
fi

# Kiem tra file ma nguon bi hong (null byte hoac bat dau bang 0xFF do loi sao chep USB),
# cung quy tac voi MO_CONG_CU.bat. Chay bang python cua nix-shell; ma thoat 7 = co file hong.
check_py='import pathlib, sys
bad = [
    p.as_posix()
    for p in sorted([*pathlib.Path(".").glob("*.py"), *pathlib.Path("hmu").rglob("*.py")])
    if b"\x00" in p.read_bytes() or p.read_bytes().startswith(b"\xff")
]
if bad:
    print("[HMU LOI] Phat hien file ma nguon bi hong (0xFF/null bytes) do loi sao chep USB:", ", ".join(bad))
    sys.exit(7)'
HMU_CHECK_PY="$check_py" nix-shell --run "python -X utf8 -c \"\$HMU_CHECK_PY\""
code=$?
if [ "$code" -eq 7 ]; then
    exit 1
elif [ "$code" -ne 0 ]; then
    echo "[HMU LOI] Khong khoi tao duoc moi truong Nix (nix-shell tra ve ma loi $code). Lan chay dau can mang de tai goi, xem thong bao o tren." >&2
    exit 1
fi

# Moi lan chay lai vao nix-shell moi, de phu thuoc moi sau khi cap nhat co hieu luc.
extra=()
while true; do
    nix-shell --run "$(printf '%q ' python -X utf8 app.py "$@" "${extra[@]}")"
    code=$?
    if [ "$code" -eq 42 ]; then
        extra=(--no-browser)
        echo
        echo "========================================================================"
        echo "[HMU CAP NHAT] Dang khoi dong lai cong cu voi phien ban moi..."
        echo "========================================================================"
        sleep 1
    elif [ "$code" -ne 0 ]; then
        echo
        echo "[HMU LOI] Ung dung dung voi ma loi $code." >&2
        if [ -f HMU_JOBS/error_report.json ]; then
            echo "[HMU BAO LOI] Kiem tra chi tiet loi tai: \"$PWD/HMU_JOBS/error_report.json\"" >&2
        fi
        exit "$code"
    else
        exit 0
    fi
done
