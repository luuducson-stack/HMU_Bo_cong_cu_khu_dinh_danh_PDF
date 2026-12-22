#!/usr/bin/env bash
# Kiểm tra công cụ HMU trên máy NixOS thật. Luôn chạy bằng: bash kiem_tra_nixos.sh [<thư mục hồ sơ> [<thư mục kết quả Windows>]]
#
# - Không tham số: kiểm môi trường, chạy test, so với mốc Windows.
# - <thư mục hồ sơ>: có thêm một thư mục dạng Data_Root; công cụ xử lý từng PDF như hàng đợi, chỉ in SỐ ĐẾM.
# - <thư mục kết quả Windows>: kết quả khử của đúng thư mục hồ sơ đó, đã làm bằng bản Windows (cùng cấu trúc thư mục).
#   Có tham số này thì so từng từ giữa hai bản và đếm số từ NixOS còn hiện mà Windows đã che.
#
# Script này không bao giờ in tên file, tên thư mục, đường dẫn của hồ sơ hay chữ đọc từ PDF.
# Mọi dòng in ra đều đi qua các hàm trong khối "IN RA" (tests/nixos/test_nix_files.py kiểm khối này).
# Phần đọc hồ sơ nằm trong benchmarks/kiem_tra_nixos.py và chỉ in số. Dữ liệu tạm nằm trong một thư mục tạm
# (đổi chỗ bằng TMPDIR nếu /tmp nhỏ) và bị xóa khi script kết thúc, kể cả khi bấm Ctrl+C.
# Thời gian chạy: vài phút cho phần test, lâu hơn nếu có thư mục hồ sơ.
set -u

goc=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd) || exit 1

# ---- IN RA: chỉ in qua các hàm trong khối này ----
so_dat=0
so_khong_dat=0
tom_tat=()

in_ra() {
    printf '%s\n' "$1"
}

dong() {
    tom_tat+=("$1")
    in_ra "$1"
}

dat() {
    so_dat=$((so_dat + 1))
    dong "[DAT] $1"
}

khong_dat() {
    so_khong_dat=$((so_khong_dat + 1))
    dong "[KHONG DAT] $1"
}
# ---- hết khối IN RA ----

case "${1:-}" in
    -h | --help)
        in_ra "Dùng: bash kiem_tra_nixos.sh [<thư mục hồ sơ> [<thư mục kết quả Windows>]]"
        exit 0
        ;;
esac
if [ "$#" -gt 2 ]; then
    in_ra "Dùng: bash kiem_tra_nixos.sh [<thư mục hồ sơ> [<thư mục kết quả Windows>]]"
    exit 2
fi
# Đường dẫn tuyệt đối trước khi đổi thư mục.
tham_so_tuyet_doi=()
so_tham_so=0
for tham_so in "$@"; do
    so_tham_so=$((so_tham_so + 1))
    if [ ! -d "$tham_so" ]; then
        in_ra "Tham số $so_tham_so không phải là một thư mục."
        exit 2
    fi
    tham_so_tuyet_doi+=("$(cd -- "$tham_so" && pwd -P)")
done
thu_muc="${tham_so_tuyet_doi[0]:-}"
ban_windows="${tham_so_tuyet_doi[1]:-}"

cd -- "$goc" || exit 1

# Mọi bước chạy trong nix-shell: vào lại chính script này, với biến báo hiệu để không vào lần nữa.
if [ -z "${HMU_KIEM_TRA_TRONG_NIX:-}" ]; then
    if ! command -v nix-shell > /dev/null 2>&1; then
        in_ra "[HMU LOI] Không thấy nix-shell. Công cụ cần Nix (NixOS hoặc Nix đã cài trên máy)."
        exit 1
    fi
    printf -v lenh '%q ' bash "$goc/kiem_tra_nixos.sh" "${tham_so_tuyet_doi[@]}"
    HMU_KIEM_TRA_TRONG_NIX=1 exec nix-shell --run "$lenh"
fi

tam=$(mktemp -d) || exit 1
trap 'rm -rf -- "$tam"' EXIT
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM

# chay_python <lệnh con> [tham số...]: benchmarks/kiem_tra_nixos.py in từng dòng "TRẠNG THÁI|nội dung" (chỉ số đếm).
# Lỗi của Python (có thể mang tên file) bị bỏ, nên khi Python dừng bất thường chỉ báo mã thoát.
# Chỉ ba trạng thái DAT, KHONG DAT, DEM được in; một dòng lạ (ví dụ thư viện in ra stdout) bị bỏ, không in lại.
chay_python() {
    local lenh_con="$1" ma trang_thai noi_dung co_dong=0
    TMPDIR="$tam" python -X utf8 benchmarks/kiem_tra_nixos.py "$@" > "$tam/ra.txt" 2> /dev/null
    ma=$?
    while IFS='|' read -r trang_thai noi_dung; do
        case "$trang_thai" in
            DAT) co_dong=1; dat "$noi_dung" ;;
            'KHONG DAT') co_dong=1; khong_dat "$noi_dung" ;;
            DEM) co_dong=1; dong "$noi_dung" ;;
            *) ;;
        esac
    done < "$tam/ra.txt"
    if [ "$ma" -ne 0 ] || [ "$co_dong" -eq 0 ]; then
        khong_dat "Bước $lenh_con dừng bất thường (mã thoát $ma)"
    fi
}

chay_unittest() {
    local ma ran ket
    python -X utf8 -m unittest discover -s tests > "$tam/unittest.txt" 2>&1
    ma=$?
    ran=$(tail -n 6 "$tam/unittest.txt" | grep -E '^Ran [0-9]+ tests? in ' | tail -n 1)
    ket=$(tail -n 6 "$tam/unittest.txt" | grep -E '^(OK|FAILED)( \(.*\))?$' | tail -n 1)
    if [ "$ma" -eq 0 ]; then
        dat "Unit test: ${ran:-không đọc được số test}; ${ket:-OK}"
    else
        khong_dat "Unit test: ${ran:-không đọc được số test}; ${ket:-mã thoát $ma}"
    fi
}

chay_corpus() {
    local ma so_dong
    python -X utf8 benchmarks/corpus_hashes.py check docs/nixos/baseline/windows_inputs.json > "$tam/corpus.txt" 2>&1
    ma=$?
    so_dong=$(wc -l < "$tam/corpus.txt")
    if [ "$ma" -eq 0 ]; then
        dat "Dữ liệu tổng hợp giống bản Windows từng byte (CORPUS OK)"
    else
        khong_dat "Dữ liệu tổng hợp khác bản Windows ($so_dong dòng báo lệch, mã thoát $ma): các so sánh sau không còn ý nghĩa"
    fi
}

# Chất lượng trang scan: ghi bộ scan tổng hợp trên máy này (benchmarks/nixos_quality.py record) rồi so với mốc Windows (compare).
# Dữ liệu là bộ tổng hợp, không phải hồ sơ của người dùng; chỉ in một dòng, với số vùng Windows che mà máy này còn hiện.
chay_do_chat_luong() {
    local ma so_lo
    if ! TMPDIR="$tam" python -X utf8 benchmarks/nixos_quality.py record "$tam/chat_luong.json" > /dev/null 2>&1; then
        khong_dat "Chất lượng trang scan: không ghi được kết quả trên máy này"
        return
    fi
    python -X utf8 benchmarks/nixos_quality.py compare docs/nixos/baseline/windows_scan_quality.json "$tam/chat_luong.json" \
        > "$tam/chat_luong.txt" 2> /dev/null
    ma=$?
    so_lo=$(sed -n 's/^SCAN QUALITY FAIL: \([0-9][0-9]*\) .*/\1/p' "$tam/chat_luong.txt")
    if [ "$ma" -eq 0 ] && grep -qx 'SCAN QUALITY OK' "$tam/chat_luong.txt"; then
        dat "Chất lượng trang scan: không vùng nào Windows che mà máy này còn hiện (SCAN QUALITY OK)"
    elif [ -n "$so_lo" ]; then
        khong_dat "Chất lượng trang scan: $so_lo vùng Windows che mà máy này còn hiện"
    else
        khong_dat "Chất lượng trang scan: so với Windows dừng bất thường (mã thoát $ma)"
    fi
}

bat_dau=$SECONDS
may=$(uname -sm)
phien_ban_nixos=$(nixos-version 2> /dev/null || true)

dong "HMU - kiểm tra trên NixOS"
chay_python moi-truong
chay_unittest
chay_corpus
chay_python parity-chu docs/nixos/baseline/windows_parity.json
chay_do_chat_luong
if [ -n "$thu_muc" ]; then
    chay_python thu-muc "$thu_muc" ${ban_windows:+"$ban_windows"}
fi

phut=$(((SECONDS - bat_dau) / 60))
in_ra ""
in_ra "===== TÓM TẮT: chép khối này gửi lại ====="
in_ra "Máy: $may${phien_ban_nixos:+, NixOS $phien_ban_nixos}"
in_ra "Kết quả: $so_dat đạt, $so_khong_dat không đạt, chạy $phut phút"
for dong_da_in in "${tom_tat[@]}"; do
    in_ra "$dong_da_in"
done
in_ra "===== HẾT ====="
[ "$so_khong_dat" -eq 0 ]
