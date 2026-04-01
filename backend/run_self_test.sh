#!/usr/bin/env bash
# README 自测流程 — 步骤 1～17（单步失败不中断，便于跑完全部）
# 建议在项目根目录执行：backend/run_self_test.sh（步骤 17 需在根目录执行 docker compose）
BASE="http://localhost:8000"
SCRIPT_DIR=$(cd "$(dirname "$0")" && pwd)
REPO_ROOT=$(cd "$SCRIPT_DIR/.." && pwd)

# 前置检查：服务是否可达
CHECK=$(curl -s -o /dev/null -w "%{http_code}" --connect-timeout 3 "$BASE/api/health/" 2>/dev/null || echo "000")
if [[ "$CHECK" == "000" || -z "$CHECK" ]]; then
  echo "错误: 无法连接 $BASE（服务未启动或不可达）"
  echo "请先启动服务，例如："
  echo "  RUN_WITH_SQLITE=1 docker compose up -d redis web"
  echo "  等待约 20 秒后，在项目根目录执行: backend/run_self_test.sh"
  exit 1
fi
echo "服务可达 (health $CHECK)，开始自测"
echo ""

echo "========== 1. 注册测试用户 =========="
R1=$(curl -s -X POST "$BASE/api/accounts/register/" \
  -H "Content-Type: application/json" \
  -d '{"username":"testviewer","email":"v@test.com","password":"Test@1234567","password_confirm":"Test@1234567"}')
echo "$R1"
code=$(echo "$R1" | python3 -c "
import sys, json
try:
    s = sys.stdin.read().strip()
    print(json.loads(s).get('code', -1) if s else -1)
except Exception:
    print(-1)
" 2>/dev/null || echo -1)
[[ "$code" == "0" || "$code" == 0 ]] && echo "✓ 预期: code=0" || echo "✗ 步骤1 可能异常 code=$code"

echo ""
echo "========== 2. admin 登录并保存 Token =========="
LOGIN_RESP=$(curl -s -X POST "$BASE/api/accounts/login/" \
  -H "Content-Type: application/json" \
  -d '{"username":"admin","password":"Admin@12345678"}')
ADMIN_TOKEN=$(echo "$LOGIN_RESP" | python3 -c "
import sys, json
try:
    s = sys.stdin.read().strip()
    if not s:
        print('')
        exit(0)
    d = json.loads(s)
    print((d.get('data') or {}).get('access', ''))
except Exception:
    print('')
" 2>/dev/null || true)
if [[ -z "$ADMIN_TOKEN" ]]; then
  echo "✗ 登录失败，无 access。响应: ${LOGIN_RESP:0:200}"
  echo "  请确认服务已启动且 admin 账号存在（RUN_WITH_SQLITE=1 启动时会自动创建）"
  exit 1
fi
echo "✓ ADMIN_TOKEN 已设置"

echo ""
echo "========== 3. 当前用户信息 =========="
R3=$(curl -s "$BASE/api/accounts/me/" -H "Authorization: Bearer $ADMIN_TOKEN")
echo "$R3"
code=$(echo "$R3" | python3 -c "import sys,json; print(json.load(sys.stdin).get('code',-1))" 2>/dev/null || echo -1)
[[ "$code" == "0" || "$code" == 0 ]] && echo "✓ 预期: code=0" || echo "✗ 步骤3 code=$code"

echo ""
echo "========== 4. viewer 登录并保存 Token =========="
VIEWER_RESP=$(curl -s -X POST "$BASE/api/accounts/login/" \
  -H "Content-Type: application/json" \
  -d '{"username":"testviewer","password":"Test@1234567"}')
VIEWER_TOKEN=$(echo "$VIEWER_RESP" | python3 -c "
import sys, json
try:
    s = sys.stdin.read().strip()
    if not s:
        print('')
        exit(0)
    d = json.loads(s)
    print((d.get('data') or {}).get('access', ''))
except Exception:
    print('')
" 2>/dev/null || true)
[[ -n "$VIEWER_TOKEN" ]] && echo "✓ VIEWER_TOKEN 已设置" || { echo "✗ viewer 登录失败（请先执行步骤1 注册 testviewer）"; exit 1; }

echo ""
echo "========== 5. viewer 访问用户列表（越权） =========="
R5=$(curl -s -w "\nHTTP_CODE:%{http_code}" "$BASE/api/accounts/users/" -H "Authorization: Bearer $VIEWER_TOKEN")
HTTP5=$(echo "$R5" | grep "HTTP_CODE:" | sed 's/HTTP_CODE://')
echo "HTTP 状态码: $HTTP5"
[[ "$HTTP5" == "403" ]] && echo "✓ 预期: 403" || echo "? 预期 403，实际 $HTTP5"

echo ""
echo "========== 6. 未带 Token 访问报表 =========="
R6=$(curl -s -w "\nHTTP_CODE:%{http_code}" "$BASE/api/reports/cards/")
HTTP6=$(echo "$R6" | grep "HTTP_CODE:" | sed 's/HTTP_CODE://')
echo "HTTP 状态码: $HTTP6"
[[ "$HTTP6" == "401" ]] && echo "✓ 预期: 401" || echo "? 预期 401，实际 $HTTP6"

echo ""
echo "========== 7. 历史数据列表（Keyset 分页） =========="
R7=$(curl -s "$BASE/api/data/all-history/?page_size=2" -H "Authorization: Bearer $ADMIN_TOKEN")
echo "$R7" | python3 -c "
import sys,json
try:
    d=json.load(sys.stdin)
    print('code:', d.get('code'))
    data=d.get('data') or {}
    print('keys:', list(data.keys())[:10] if isinstance(data,dict) else 'N/A')
except Exception as e: print('parse:', e)
" 2>/dev/null || true
code7=$(echo "$R7" | python3 -c "import sys,json; d=json.load(sys.stdin); print(d.get('code',-1))" 2>/dev/null || echo -1)
[[ "$code7" == "0" || "$code7" == 0 ]] && echo "✓ 预期: code=0, data 含 results/next_cursor/has_next/page_size" || echo "? 步骤7 code=$code7（用 SQLite 时可能 50000，需 MySQL 才有数据）"

echo ""
echo "========== 8. 主数据列表（Keyset 分页） =========="
R8=$(curl -s "$BASE/api/data/main/?page_size=2" -H "Authorization: Bearer $ADMIN_TOKEN")
code8=$(echo "$R8" | python3 -c "import sys,json; d=json.load(sys.stdin); print(d.get('code',-1))" 2>/dev/null || echo -1)
[[ "$code8" == "0" || "$code8" == 0 ]] && echo "✓ 预期: code=0" || echo "? 步骤8 code=$code8"

echo ""
echo "========== 9. 报表卡片（8 个指标） =========="
R9=$(curl -s "$BASE/api/reports/cards/" -H "Authorization: Bearer $ADMIN_TOKEN")
n9=$(echo "$R9" | python3 -c "import sys,json; d=json.load(sys.stdin).get('data') or {}; print(len([k for k in d if isinstance(d.get(k),(int,float,str))]))" 2>/dev/null || echo 0)
code9=$(echo "$R9" | python3 -c "import sys,json; print(json.load(sys.stdin).get('code',-1))" 2>/dev/null || echo -1)
echo "code=$code9, 卡片指标数: $n9"
[[ "$code9" == "0" || "$code9" == 0 ]] && [[ "$n9" -ge "1" ]] && echo "✓ 有卡片数据" || echo "? 检查 code/data"

echo ""
echo "========== 10. 报表图表 - 日新增主播 =========="
R10=$(curl -s "$BASE/api/reports/charts/daily-new-anchors/" -H "Authorization: Bearer $ADMIN_TOKEN")
code10=$(echo "$R10" | python3 -c "import sys,json; print(json.load(sys.stdin).get('code',-1))" 2>/dev/null)
[[ "$code10" == "0" || "$code10" == 0 ]] && echo "✓ code=0" || echo "✗ 步骤10 code=$code10"

echo ""
echo "========== 11. 报表图表 - 日采集主播数 =========="
R11=$(curl -s "$BASE/api/reports/charts/daily-collected-anchors/" -H "Authorization: Bearer $ADMIN_TOKEN")
code11=$(echo "$R11" | python3 -c "import sys,json; print(json.load(sys.stdin).get('code',-1))" 2>/dev/null)
[[ "$code11" == "0" || "$code11" == 0 ]] && echo "✓ code=0" || echo "✗ 步骤11 code=$code11"

echo ""
echo "========== 12. 报表图表 - 热度排行 =========="
R12=$(curl -s "$BASE/api/reports/charts/daily-heat-rank/" -H "Authorization: Bearer $ADMIN_TOKEN")
code12=$(echo "$R12" | python3 -c "import sys,json; print(json.load(sys.stdin).get('code',-1))" 2>/dev/null)
[[ "$code12" == "0" || "$code12" == 0 ]] && echo "✓ code=0" || echo "✗ 步骤12 code=$code12"

echo ""
echo "========== 13. 报表图表 - 状态占比 =========="
R13=$(curl -s "$BASE/api/reports/charts/status-distribution/" -H "Authorization: Bearer $ADMIN_TOKEN")
code13=$(echo "$R13" | python3 -c "import sys,json; print(json.load(sys.stdin).get('code',-1))" 2>/dev/null)
[[ "$code13" == "0" || "$code13" == 0 ]] && echo "✓ code=0" || echo "✗ 步骤13 code=$code13"

echo ""
echo "========== 14. 发起导出并取下载 Token =========="
EXPORT_RESP=$(curl -s -X POST "$BASE/api/exports/all-history/" \
  -H "Authorization: Bearer $ADMIN_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"filters":{"start_time":"2025-01-01","end_time":"2025-01-08"}}')
echo "$EXPORT_RESP"
DOWNLOAD_TOKEN=$(echo "$EXPORT_RESP" | python3 -c "import sys,json; d=json.load(sys.stdin); data=d.get('data') or {}; print(data.get('download_token','') or data.get('task_id',''))" 2>/dev/null || true)
[[ -n "$DOWNLOAD_TOKEN" ]] && echo "✓ DOWNLOAD_TOKEN 已设置" || echo "? 可能为异步 task_id 或无 data（SQLite 下导出可能 50000）"

echo ""
echo "========== 15. 首次下载导出文件 =========="
R15=$(curl -s -w "\nHTTP_CODE:%{http_code}" "$BASE/api/exports/download/$DOWNLOAD_TOKEN/" -H "Authorization: Bearer $ADMIN_TOKEN" -o /tmp/export_test.xlsx)
HTTP15=$(echo "$R15" | grep "HTTP_CODE:" | sed 's/HTTP_CODE://')
echo "HTTP 状态码: $HTTP15"
size=$(wc -c < /tmp/export_test.xlsx 2>/dev/null || echo 0)
[[ "$HTTP15" == "200" && "$size" -gt 0 ]] && echo "✓ 200，文件大小 $size" || echo "? 状态 $HTTP15，大小 $size（异步可能 202）"

echo ""
echo "========== 16. 同一 Token 再次下载（应失败） =========="
R16=$(curl -s -w "\nHTTP_CODE:%{http_code}" "$BASE/api/exports/download/$DOWNLOAD_TOKEN/" -H "Authorization: Bearer $ADMIN_TOKEN")
HTTP16=$(echo "$R16" | grep "HTTP_CODE:" | sed 's/HTTP_CODE://')
echo "HTTP 状态码: $HTTP16"
[[ "$HTTP16" == "400" || "$HTTP16" == "404" ]] && echo "✓ 预期 400/404" || echo "? 实际 $HTTP16"

echo ""
echo "========== 17. 审计日志条数 =========="
(cd "$REPO_ROOT" && docker compose exec web python manage.py shell -c "from apps.audit.models import AuditLog; print('audit_count:', AuditLog.objects.count())") 2>/dev/null || echo "? 需在项目根目录执行且 web 容器在运行"
echo ""
echo "========== 自测流程执行完毕 =========="
