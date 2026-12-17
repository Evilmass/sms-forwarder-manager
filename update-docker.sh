#!/usr/bin/env bash
# Linux / 群晖：在已完成首次部署的仓库中拉取代码并更新 Docker Compose 服务。
set -Eeuo pipefail

log() {
    printf '[%s] %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*"
}

fail() {
    log "错误：$*" >&2
    exit 1
}

usage() {
    cat <<'EOF'
用法：bash update-docker.sh [--frontend-only]

默认：拉取当前分支的远程更新，构建前后端，更新 Compose 中的全部服务。
--frontend-only：拉取代码后仅构建和更新前端，适合独立的前端修复。

要求：Bash、Git、支持 --wait / --wait-timeout 的 Docker Compose v2，
      当前用户能访问 Docker，仓库已有 .env 和首次部署所需的数据目录。
EOF
}

main() {
    local frontend_only=false
    case "${1:-}" in
        '') ;;
        --frontend-only) frontend_only=true; shift ;;
        -h|--help) usage; return ;;
        *) usage >&2; fail "不支持的参数：$1" ;;
    esac
    [[ $# -eq 0 ]] || fail '参数过多'

    local repo_dir
    repo_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
    cd -- "$repo_dir"
    command -v git >/dev/null || fail '未安装 Git'
    command -v docker >/dev/null || fail '未安装 Docker 或 docker 不在 PATH 中'
    [[ -f docker-compose.yml && -f .env ]] || fail '请先按 README 完成首次部署并配置仓库根目录的 .env'
    [[ "$(git rev-parse --show-prefix)" == '' ]] || fail '请将脚本放在管理端 Git 仓库根目录'

    # 锁放在 Git 元数据目录，避免更新任务重叠，也不会混入构建或业务数据。
    update_lock_dir="$(git rev-parse --absolute-git-dir)/update-docker.lock"
    mkdir -- "$update_lock_dir" 2>/dev/null || fail "已有更新任务或无法创建锁：$update_lock_dir"
    trap 'rmdir -- "$update_lock_dir" 2>/dev/null || true' EXIT
    trap 'exit 130' INT
    trap 'exit 143' TERM
    local phase='检查运行环境'
    trap 'log "更新失败（${phase}），请处理错误后重新运行；不会自动回退代码或数据库。" >&2' ERR

    local -a compose=(docker compose --env-file .env -f docker-compose.yml)
    "${compose[@]}" version >/dev/null
    local up_help
    up_help=$("${compose[@]}" up --help)
    [[ "$up_help" == *--wait-timeout* ]] || fail '请升级 Docker Compose v2：当前版本不支持 --wait-timeout'
    docker info >/dev/null

    git diff --quiet && git diff --cached --quiet || fail '存在未提交的已跟踪文件改动，请先提交或自行保存后再更新'
    local branch remote upstream old_commit new_commit
    branch=$(git symbolic-ref --quiet --short HEAD) || fail '当前处于 detached HEAD，请先切换到部署分支'
    upstream=$(git rev-parse --abbrev-ref --symbolic-full-name '@{upstream}') || fail '当前分支未设置 upstream，请先配置要跟踪的远程分支'
    remote=$(git config --get "branch.${branch}.remote")
    [[ -n "$remote" && "$remote" != '.' ]] || fail '当前分支必须跟踪远程仓库分支'
    old_commit=$(git rev-parse --short HEAD)

    phase='拉取代码'
    log "拉取 $upstream，当前版本 $old_commit"
    export GIT_TERMINAL_PROMPT=0
    local ssh_command
    ssh_command=${GIT_SSH_COMMAND:-$(git config --get core.sshCommand || true)}
    export GIT_SSH_COMMAND="${ssh_command:-ssh} -o BatchMode=yes"
    git fetch -- "$remote"
    git merge-base --is-ancestor HEAD '@{upstream}' || fail '本地分支领先于远程或已分叉，请先自行处理；脚本不会强制覆盖'
    git merge --ff-only '@{upstream}'
    new_commit=$(git rev-parse --short HEAD)

    phase='检查 Compose 配置'
    "${compose[@]}" config --quiet

    # 构建失败时不动运行中的容器；即使代码没变化也允许重跑，以恢复上次失败的更新。
    phase='构建镜像'
    if "$frontend_only"; then
        log "构建前端镜像，版本 $new_commit"
        "${compose[@]}" build frontend
    else
        log "构建前后端镜像，版本 $new_commit"
        "${compose[@]}" build backend frontend
    fi

    phase='更新容器并等待健康检查'
    if "$frontend_only"; then
        "${compose[@]}" up -d --no-build --no-deps --wait --wait-timeout 180 frontend
    else
        "${compose[@]}" up -d --no-build --wait --wait-timeout 180
    fi
    "${compose[@]}" ps
    log "更新完成：$old_commit -> $new_commit。浏览器可按 Ctrl+F5 刷新页面。"
}

# 先解析函数再执行；最后同一行退出，避免 git 更新本脚本后继续读取变化的文件尾部。
main "$@"; exit 0
