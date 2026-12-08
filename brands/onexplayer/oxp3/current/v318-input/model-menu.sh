#!/usr/bin/env bash
set -euo pipefail

root='/var/lib/boiler/oxp3/input-diagnostic'
receipt='348275a1b2cdee26df2b44f7cbf92e7ead000cab246302803bb65673c3a48065'

choose() {
    local action
    case "$1" in
        1) action=install; set -- "$receipt" ;;
        2) action=remove; set -- ;;
        3) action=status; set -- ;;
        *) printf '请输入 1、2 或 3。\n' >&2; return 2 ;;
    esac

    if (( EUID == 0 )); then
        /usr/bin/python3 -I -B "$root/boot-test.py" "$action" "$@"
    else
        sudo -- /usr/bin/python3 -I -B "$root/boot-test.py" "$action" "$@"
    fi
}

if (( $# > 0 )); then
    [[ $# == 1 ]] || exit 2
    choose "$1"
    exit
fi
printf '\nOP3 手柄输入试装\n\n'
printf '  1  仅本次开机启用\n  2  撤回试装或已识别的旧输入修复\n  3  查看状态\n\n'
while IFS= read -r -p '请选择 [1/2/3]：' choice; do
    case "$choice" in
        1|2|3) choose "$choice"; exit ;;
        *) printf '请输入 1、2 或 3。\n' ;;
    esac
done
