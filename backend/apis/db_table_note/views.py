import csv
import io
import json
import logging
import re
from pathlib import Path

import pymysql
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods

from apps.db_table_note.models import ZDbTableNote, ZDbTableNoteConnection
from apps.users.decorators import require_valid_token

logger = logging.getLogger('apis.db_table_note')

# 兼容旧版：连接配置曾存于 config/db_table_note_config.json，
# 现已迁移到数据库 z_db_table_note_connection；此路径仅用于首次迁移时读取。
CONFIG_PATH = Path(__file__).resolve().parents[2] / 'config' / 'db_table_note_config.json'


def _load_legacy_json_connections():
    """读取旧版 json 连接配置（仅迁移用）；失败返回空列表。"""
    try:
        with open(CONFIG_PATH, 'r', encoding='utf-8') as f:
            data = json.load(f)
        return data.get('connections') or []
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return []


def _migrate_legacy_connections():
    """首次访问时，把旧 json 里的连接迁入数据库（已存在则跳过）。"""
    legacy = _load_legacy_json_connections()
    for c in legacy:
        conn_id = str(c.get('id', '')).strip()
        if not conn_id:
            continue
        ZDbTableNoteConnection.objects.get_or_create(
            connection_id=conn_id,
            defaults={
                'name': (c.get('name') or '').strip() or conn_id,
                'host': c.get('host', ''),
                'port': int(c.get('port') or 3306),
                'user': c.get('user', ''),
                'password': c.get('password', ''),
                'database': c.get('database', ''),
            },
        )


def _load_connections():
    """从数据库读取连接配置（含密码，仅后端内部使用）。"""
    _migrate_legacy_connections()
    return list(ZDbTableNoteConnection.objects.all().order_by('id'))


# 支持的数据库类型 -> 默认端口
DB_TYPE_DEFAULT_PORT = {'mysql': 3306, 'postgre': 5432}


def _connection_row_to_dict(m):
    return {
        'id': m.connection_id,
        'name': m.name,
        'host': m.host,
        'port': m.port,
        'user': m.user,
        'password': m.password,
        'database': m.database,
        'db_type': m.db_type or 'mysql',
        'schema_name': m.schema_name or 'public',
    }


def _parse_body(request):
    try:
        return json.loads(request.body or '{}')
    except json.JSONDecodeError:
        return None


def _connection_by_id(conn_id):
    _migrate_legacy_connections()
    try:
        m = ZDbTableNoteConnection.objects.get(connection_id=str(conn_id))
    except ZDbTableNoteConnection.DoesNotExist:
        return None
    return _connection_row_to_dict(m)


def _public_connection(c):
    """返回给前端的连接信息（不含密码，只标记是否已配密码）。"""
    return {
        'id': c.get('id', ''),
        'name': c.get('name', ''),
        'host': c.get('host', ''),
        'port': c.get('port', 3306),
        'user': c.get('user', ''),
        'database': c.get('database', ''),
        'db_type': c.get('db_type', 'mysql'),
        'schema_name': c.get('schema_name', 'public'),
        'has_password': bool(c.get('password', '')),
    }


def _db_type(cfg):
    """连接配置的数据库类型（mysql / postgre），缺省为 mysql。"""
    return (cfg.get('db_type') or 'mysql').lower()


def _open_conn(cfg):
    """按数据库类型建立连接（autocommit=True）：mysql -> pymysql，postgre -> psycopg2。"""
    port = cfg.get('port')
    try:
        port = int(port)
    except (TypeError, ValueError):
        port = DB_TYPE_DEFAULT_PORT.get(_db_type(cfg), 3306)

    db_type = _db_type(cfg)
    if db_type == 'postgre':
        # 延迟导入：未使用 PostgreSQL 的环境不强制依赖 psycopg2
        import psycopg2
        conn = psycopg2.connect(
            host=cfg.get('host', ''),
            port=port,
            user=cfg.get('user', ''),
            password=cfg.get('password', ''),
            dbname=cfg.get('database', ''),
            connect_timeout=10,
        )
        conn.autocommit = True
        return conn
    if db_type == 'mysql':
        return pymysql.connect(
            host=cfg.get('host', ''),
            port=port,
            user=cfg.get('user', ''),
            password=cfg.get('password', ''),
            database=cfg.get('database', ''),
            charset='utf8mb4',
            autocommit=True,
        )
    raise ValueError('不支持的数据库类型: %s' % db_type)


def _pg_schema(cfg):
    """PostgreSQL 使用的模式名，缺省 public。"""
    return (cfg.get('schema_name') or 'public').strip() or 'public'


def _table_note_public(m):
    return {
        'id': m.id,
        'connection_id': m.connection_id,
        'table_name': m.table_name,
        'note': m.note or '',
        'sql_records': m.sql_records or '',
        'field_notes': m.field_notes or '',
        'update_time': m.update_time.strftime('%Y-%m-%d %H:%M:%S'),
    }


def _parse_field_notes(field_notes):
    """解析字段手动备注 JSON 字符串为 dict；失败返回空 dict。"""
    if not field_notes:
        return {}
    try:
        data = json.loads(field_notes)
        return data if isinstance(data, dict) else {}
    except (json.JSONDecodeError, TypeError):
        return {}


def _fetch_table_columns(cfg, table_name):
    """读取某表全部字段：字段名 + 字段注释（按 ORDINAL_POSITION 排序）。"""
    conn = _open_conn(cfg)
    try:
        with conn.cursor() as cur:
            if _db_type(cfg) == 'postgre':
                # 字段注释：col_description(表oid, 字段序号)；ordinal_position 即 attnum
                cur.execute(
                    'SELECT c.column_name, '
                    "col_description(format('%%I.%%I', c.table_schema, c.table_name)::regclass, c.ordinal_position) "
                    'FROM information_schema.columns c '
                    'WHERE c.table_schema = %s AND c.table_name = %s '
                    'ORDER BY c.ordinal_position',
                    (_pg_schema(cfg), table_name),
                )
            else:
                cur.execute(
                    'SELECT column_name, column_comment '
                    'FROM information_schema.columns '
                    'WHERE table_schema = %s AND table_name = %s '
                    'ORDER BY ordinal_position',
                    (cfg.get('database', ''), table_name),
                )
            rows = cur.fetchall()
    finally:
        conn.close()
    return [{'name': name, 'comment': comment or ''} for name, comment in rows]


MAX_IMPORT_BYTES = 10 * 1024 * 1024
MAX_IMPORT_ROWS = 10000


def _quote_identifier(cfg, name):
    """为已从目标库元数据校验的标识符添加数据库对应引号。"""
    if _db_type(cfg) == 'postgre':
        return '"%s"' % name.replace('"', '""')
    return '`%s`' % name.replace('`', '``')


@csrf_exempt
@require_http_methods(['POST'])
@require_valid_token
def import_query_csv(request):
    """将 CSV 导入指定连接/表；主键或唯一键冲突时整体回滚，不覆盖、不忽略。"""
    conn_id = (request.POST.get('connection_id') or '').strip()
    table_name = (request.POST.get('table_name') or '').strip()
    uploaded = request.FILES.get('file')
    if not conn_id or not table_name or not uploaded:
        return JsonResponse({'code': 400, 'message': '请选择目标连接、目标表和 CSV 文件'}, status=400)
    if uploaded.size > MAX_IMPORT_BYTES:
        return JsonResponse({'code': 400, 'message': '文件不能超过 10 MB'}, status=400)
    cfg = _connection_by_id(conn_id)
    if not cfg:
        return JsonResponse({'code': 404, 'message': '目标连接不存在'}, status=404)

    try:
        text = uploaded.read(MAX_IMPORT_BYTES + 1).decode('utf-8-sig')
        if len(text.encode('utf-8')) > MAX_IMPORT_BYTES:
            raise ValueError('文件不能超过 10 MB')
        reader = csv.reader(io.StringIO(text, newline=''))
        headers = next(reader, None)
        if not headers or any(not h for h in headers) or len(set(headers)) != len(headers):
            raise ValueError('CSV 首行必须包含不重复的字段名')
        rows = list(reader)
        if len(rows) > MAX_IMPORT_ROWS:
            raise ValueError('单次最多导入 10000 行')
        if any(len(row) != len(headers) for row in rows):
            raise ValueError('CSV 数据行的字段数与表头不一致')

        conn = _open_conn(cfg)
        try:
            with conn.cursor() as cur:
                if _db_type(cfg) == 'postgre':
                    cur.execute(
                        'SELECT column_name, is_identity, is_generated, column_default '
                        'FROM information_schema.columns '
                        'WHERE table_schema = %s AND table_name = %s ORDER BY ordinal_position',
                        (_pg_schema(cfg), table_name),
                    )
                    column_info = cur.fetchall()
                    generated_columns = {
                        row[0] for row in column_info
                        if row[1] == 'YES' or row[2] == 'ALWAYS'
                        or (row[3] or '').startswith('nextval(')
                    }
                else:
                    cur.execute(
                        'SELECT column_name, extra FROM information_schema.columns '
                        'WHERE table_schema = %s AND table_name = %s ORDER BY ordinal_position',
                        (cfg.get('database', ''), table_name),
                    )
                    column_info = cur.fetchall()
                    generated_columns = {
                        row[0] for row in column_info
                        if any(marker in (row[1] or '').lower() for marker in ('auto_increment', 'generated'))
                    }
                allowed = {row[0] for row in column_info}
                if not allowed or not set(headers).issubset(allowed):
                    raise ValueError('目标表不存在，或 CSV 包含目标表中不存在的字段')
                insert_headers = [col for col in headers if col not in generated_columns]
                table_ident = _quote_identifier(cfg, table_name)
                if _db_type(cfg) == 'postgre':
                    table_ident = '%s.%s' % (_quote_identifier(cfg, _pg_schema(cfg)), table_ident)
                if not insert_headers and rows:
                    # 只有自增/生成列时，让数据库为每行生成默认值。
                    sql = ('INSERT INTO %s DEFAULT VALUES' if _db_type(cfg) == 'postgre'
                           else 'INSERT INTO %s () VALUES ()') % table_ident
                else:
                    columns_sql = ', '.join(_quote_identifier(cfg, col) for col in insert_headers)
                    placeholders = ', '.join(['%s'] * len(insert_headers))
                    sql = 'INSERT INTO %s (%s) VALUES (%s)' % (table_ident, columns_sql, placeholders)
                insert_indexes = [headers.index(col) for col in insert_headers]
                insert_rows = [[row[i] for i in insert_indexes] for row in rows]
                conn.autocommit = False
                try:
                    if rows and insert_headers:
                        cur.executemany(sql, insert_rows)
                    elif rows:
                        for _ in rows:
                            cur.execute(sql)
                    conn.commit()
                except Exception:
                    conn.rollback()
                    raise
            return JsonResponse({
                'code': 0,
                'data': {
                    'imported': len(rows),
                    'ignored_generated_columns': [col for col in headers if col in generated_columns],
                },
            })
        finally:
            conn.close()
    except UnicodeDecodeError:
        return JsonResponse({'code': 400, 'message': '文件必须是 UTF-8 编码的 CSV'}, status=400)
    except ValueError as e:
        return JsonResponse({'code': 400, 'message': str(e)}, status=400)
    except Exception as e:
        logger.exception('导入 CSV 失败: %s/%s', conn_id, table_name)
        return JsonResponse({'code': 500, 'message': '导入失败；如遇主键/唯一键重复，整批数据均未写入。详情：%s' % e}, status=500)


@csrf_exempt
@require_http_methods(['GET'])
@require_valid_token
def connection_list(request):
    """连接列表（脱敏，不回传密码）。"""
    _migrate_legacy_connections()
    return JsonResponse({
        'code': 0,
        'data': [_public_connection(_connection_row_to_dict(c)) for c in _load_connections()],
    })


@csrf_exempt
@require_http_methods(['POST'])
@require_valid_token
def connection_save(request):
    """新增/编辑连接配置（存数据库）；编辑时 password 留空表示保持原密码不变。"""
    body = _parse_body(request)
    if body is None:
        return JsonResponse({'code': 400, 'message': '请求体格式错误'}, status=400)
    conn_id = (body.get('id') or '').strip()
    host = (body.get('host') or '').strip()
    user = (body.get('user') or '').strip()
    database = (body.get('database') or '').strip()
    if not conn_id:
        return JsonResponse({'code': 400, 'message': '连接标识不能为空'}, status=400)
    if not host or not user or not database:
        return JsonResponse({'code': 400, 'message': '地址、用户名、数据库不能为空'}, status=400)

    port = body.get('port') or 3306
    try:
        port = int(port)
    except (TypeError, ValueError):
        port = 3306

    db_type = (body.get('db_type') or 'mysql').strip().lower()
    if db_type not in DB_TYPE_DEFAULT_PORT:
        return JsonResponse({'code': 400, 'message': '不支持的数据库类型：%s' % db_type}, status=400)
    schema_name = (body.get('schema_name') or '').strip() or 'public'

    try:
        m = ZDbTableNoteConnection.objects.get(connection_id=conn_id)
    except ZDbTableNoteConnection.DoesNotExist:
        m = None

    password = (body.get('password') or '').strip()
    if m is None:
        # 新增：密码必填
        if not password:
            return JsonResponse({'code': 400, 'message': '新增连接时密码不能为空'}, status=400)
        ZDbTableNoteConnection.objects.create(
            connection_id=conn_id,
            name=(body.get('name') or '').strip() or conn_id,
            host=host,
            port=port,
            user=user,
            password=password,
            database=database,
            db_type=db_type,
            schema_name=schema_name,
        )
    else:
        # 编辑：password 留空保持原密码
        if not password:
            password = m.password
        m.name = (body.get('name') or '').strip() or m.name or conn_id
        m.host = host
        m.port = port
        m.user = user
        m.password = password
        m.database = database
        m.db_type = db_type
        m.schema_name = schema_name
        m.save()

    return JsonResponse({'code': 0, 'message': '保存成功'})


@csrf_exempt
@require_http_methods(['POST'])
@require_valid_token
def connection_delete(request):
    """删除连接配置。"""
    body = _parse_body(request)
    if body is None:
        return JsonResponse({'code': 400, 'message': '请求体格式错误'}, status=400)
    conn_id = (body.get('id') or '').strip()
    if not conn_id:
        return JsonResponse({'code': 400, 'message': '连接标识不能为空'}, status=400)
    ZDbTableNoteConnection.objects.filter(connection_id=conn_id).delete()
    return JsonResponse({'code': 0, 'message': '已删除'})


@csrf_exempt
@require_http_methods(['GET'])
@require_valid_token
def table_list(request):
    """获取连接下所有表（表名 + 表注释），附该表是否已有备注。

    表注释优先使用本地手动备注（note），否则回退数据库表注释：
    - 手动备注过某表后，重新引入/刷新该库时手动备注不丢失（仍显示手动备注）。
    - 备注值存储于主库 z_db_table_note，与数据库本身注释解耦。
    """
    conn_id = (request.GET.get('connection_id') or '').strip()
    keyword = (request.GET.get('keyword') or '').strip()
    cfg = _connection_by_id(conn_id)
    if not cfg:
        return JsonResponse({'code': 404, 'message': '连接配置不存在'}, status=404)

    try:
        conn = _open_conn(cfg)
    except Exception as e:
        logger.exception('连接数据库失败: %s', conn_id)
        return JsonResponse({'code': 500, 'message': '连接数据库失败：%s' % e}, status=500)

    try:
        with conn.cursor() as cur:
            if _db_type(cfg) == 'postgre':
                # 表注释：obj_description 取 pg_class 注释；%%I 为 psycopg2 下转义后的 %I
                cur.execute(
                    'SELECT t.table_name, '
                    "obj_description(format('%%I.%%I', t.table_schema, t.table_name)::regclass, 'pg_class') "
                    'FROM information_schema.tables t '
                    'WHERE t.table_schema = %s ORDER BY t.table_name',
                    (_pg_schema(cfg),),
                )
            else:
                cur.execute(
                    'SELECT table_name, table_comment '
                    'FROM information_schema.tables '
                    'WHERE table_schema = %s ORDER BY table_name',
                    (cfg.get('database', ''),),
                )
            rows = cur.fetchall()
    finally:
        conn.close()

    # 本地手动备注：表名 -> {note, sql_records, field_notes}
    note_map = {
        m.table_name: m
        for m in ZDbTableNote.objects.filter(connection_id=conn_id)
    }
    data = []
    for table_name, table_comment in rows:
        m = note_map.get(table_name)
        # 手动备注优先，空则回退数据库注释
        note = (m.note or '') if m else ''
        sql_records = (m.sql_records or '') if m else ''
        field_notes = (m.field_notes or '') if m else ''
        comment = note.strip() or (table_comment or '')
        if keyword and keyword.lower() not in str(table_name).lower() \
                and keyword not in comment:
            continue
        data.append({
            'table_name': table_name,
            'comment': comment,
            'db_comment': table_comment or '',
            'note': note,
            'sql_records': sql_records,
            'field_notes': field_notes,
            'has_note': table_name in note_map,
        })
    # 已备注的表优先展示在前面，同组内按表名排序
    data.sort(key=lambda x: (not x['has_note'], x['table_name'].lower()))
    return JsonResponse({'code': 0, 'data': data})


@csrf_exempt
@require_http_methods(['GET'])
@require_valid_token
def table_fields(request):
    """按需加载某表的字段注释（默认不展示，手动触发时调用）。

    返回每字段：name / comment（数据库注释）/ manual（手动备注）/ final_comment（拼接结果）。
    拼接规则：手动备注 优先于 数据库注释。
    """
    conn_id = (request.GET.get('connection_id') or '').strip()
    table_name = (request.GET.get('table_name') or '').strip()
    if not conn_id or not table_name:
        return JsonResponse({'code': 400, 'message': '缺少 connection_id 或 table_name'}, status=400)
    cfg = _connection_by_id(conn_id)
    if not cfg:
        return JsonResponse({'code': 404, 'message': '连接配置不存在'}, status=404)

    try:
        columns = _fetch_table_columns(cfg, table_name)
    except Exception as e:
        logger.exception('读取字段失败: %s/%s', conn_id, table_name)
        return JsonResponse({'code': 500, 'message': '读取字段失败：%s' % e}, status=500)

    try:
        m = ZDbTableNote.objects.get(connection_id=conn_id, table_name=table_name)
        manual_map = _parse_field_notes(m.field_notes)
    except ZDbTableNote.DoesNotExist:
        manual_map = {}

    data = []
    for col in columns:
        name = col['name']
        manual = (manual_map.get(name) or '').strip()
        final = manual or (col['comment'] or '')
        data.append({
            'name': name,
            'comment': col['comment'],
            'manual': manual,
            'final_comment': final,
        })
    return JsonResponse({'code': 0, 'data': data})


@csrf_exempt
@require_http_methods(['GET'])
@require_valid_token
def note_get(request):
    """获取某连接某表的备注与执行 SQL。"""
    conn_id = (request.GET.get('connection_id') or '').strip()
    table_name = (request.GET.get('table_name') or '').strip()
    if not conn_id or not table_name:
        return JsonResponse({'code': 400, 'message': '缺少 connection_id 或 table_name'}, status=400)
    try:
        m = ZDbTableNote.objects.get(connection_id=conn_id, table_name=table_name)
    except ZDbTableNote.DoesNotExist:
        return JsonResponse({'code': 0, 'data': {'note': '', 'sql_records': '', 'field_notes': ''}})
    return JsonResponse({'code': 0, 'data': _table_note_public(m)})


@csrf_exempt
@require_http_methods(['POST'])
@require_valid_token
def note_save(request):
    """保存某连接某表的备注、执行 SQL 及字段手动备注（未传字段保持原值）。"""
    body = _parse_body(request)
    if body is None:
        return JsonResponse({'code': 400, 'message': '请求体格式错误'}, status=400)
    conn_id = (body.get('connection_id') or '').strip()
    table_name = (body.get('table_name') or '').strip()
    if not conn_id or not table_name:
        return JsonResponse({'code': 400, 'message': '缺少 connection_id 或 table_name'}, status=400)

    try:
        m = ZDbTableNote.objects.get(connection_id=conn_id, table_name=table_name)
    except ZDbTableNote.DoesNotExist:
        m = None

    # 未传入的字段保持原值，避免部分更新时清空其它内容
    note = m.note if m else ''
    sql_records = m.sql_records if m else ''
    field_notes = m.field_notes if m else ''

    if 'note' in body:
        note = (body.get('note') or '').strip()
    if 'sql_records' in body:
        sql_records = (body.get('sql_records') or '').strip()
    if 'field_notes' in body:
        f = body.get('field_notes')
        if isinstance(f, dict):
            field_notes = json.dumps(f, ensure_ascii=False)
        else:
            field_notes = (f or '').strip()

    m, _ = ZDbTableNote.objects.update_or_create(
        connection_id=conn_id,
        table_name=table_name,
        defaults={
            'note': note,
            'sql_records': sql_records,
            'field_notes': field_notes,
        },
    )
    return JsonResponse({'code': 0, 'message': '保存成功', 'data': _table_note_public(m)})


# 执行 SQL 的最大返回行数（防止大结果撑爆内存/响应）
MAX_QUERY_ROWS = 500
# 允许执行的查询类语句
_QUERY_KEYWORDS = ('SELECT', 'SHOW', 'DESCRIBE', 'DESC', 'EXPLAIN', 'WITH')
# 允许执行的写操作语句
_WRITE_KEYWORDS = ('UPDATE', 'DELETE', 'INSERT')
# 需要 WHERE 保护的写操作：删改已有数据时，无 WHERE 会全表生效，必须确认（force=true）
_WHERE_REQUIRED_KEYWORDS = ('UPDATE', 'DELETE')


def _strip_sql_noise(sql):
    """去除 SQL 中的注释与字符串，仅保留结构，用于关键字 / WHERE 判断。"""
    s = re.sub(r"--[^\n]*", ' ', sql)
    s = re.sub(r"/\*.*?\*/", ' ', s, flags=re.S)
    s = re.sub(r"'(?:[^'\\]|\\.)*'", ' ', s)
    s = re.sub(r'"(?:[^"\\]|\\.)*"', ' ', s)
    return s


def _has_where(sql):
    """判断 SQL 是否含 WHERE 条件（排除注释与字符串内的 where）。"""
    return bool(re.search(r'\bWHERE\b', _strip_sql_noise(sql), re.IGNORECASE))


@csrf_exempt
@require_http_methods(['POST'])
@require_valid_token
def sql_execute(request):
    """执行 SQL 并返回结果。

    - 查询类（SELECT/SHOW/DESCRIBE/EXPLAIN）：返回 { columns, rows, row_count, truncated }。
    - 写操作（INSERT/UPDATE/DELETE）：返回 { is_write, affected }；
      UPDATE/DELETE 无 WHERE 条件时必须携带 force=true（前端已让用户确认）否则拒绝。

    body: { connection_id, sql, force? }
    """
    body = _parse_body(request)
    if body is None:
        return JsonResponse({'code': 400, 'message': '请求体格式错误'}, status=400)
    conn_id = (body.get('connection_id') or '').strip()
    sql = (body.get('sql') or '').strip()
    if not conn_id or not sql:
        return JsonResponse({'code': 400, 'message': '缺少 connection_id 或 sql'}, status=400)
    cfg = _connection_by_id(conn_id)
    if not cfg:
        return JsonResponse({'code': 404, 'message': '连接配置不存在'}, status=404)

    stripped = _strip_sql_noise(sql)
    first_word = (stripped.strip().split(None, 1) or [''])[0].upper()
    if first_word not in _QUERY_KEYWORDS + _WRITE_KEYWORDS:
        return JsonResponse(
            {'code': 400, 'message': '仅支持 SELECT/SHOW/DESCRIBE/EXPLAIN 查询及 INSERT/UPDATE/DELETE 操作'},
            status=400,
        )

    if first_word == 'WITH':
        # CTE：主体若为 INSERT/UPDATE/DELETE 则按写操作处理，否则为查询
        is_write = bool(re.search(r'\b(?:INSERT|UPDATE|DELETE)\b', stripped, re.IGNORECASE))
        needs_where = bool(re.search(r'\b(?:UPDATE|DELETE)\b', stripped, re.IGNORECASE))
    else:
        is_write = first_word in _WRITE_KEYWORDS
        needs_where = first_word in _WHERE_REQUIRED_KEYWORDS
    force = body.get('force') in (True, 'true', '1', 1)
    if needs_where and not _has_where(sql) and not force:
        return JsonResponse(
            {'code': 400, 'message': '该语句没有 WHERE 条件，将影响全表数据，请确认后再执行'},
            status=400,
        )

    conn = None
    try:
        conn = _open_conn(cfg)
        with conn.cursor() as cur:
            cur.execute(sql)
            if is_write:
                affected = cur.rowcount
                return JsonResponse({'code': 0, 'data': {'is_write': True, 'affected': affected}})
            rows = cur.fetchall()
            columns = [d[0] for d in cur.description or []]
            if len(rows) > MAX_QUERY_ROWS:
                rows = rows[:MAX_QUERY_ROWS]
                truncated = True
            else:
                truncated = False
        # 结果统一转字符串，避免 JSON 序列化 datetime/Decimal 报错
        data_rows = [[None if v is None else str(v) for v in row] for row in rows]
        return JsonResponse({
            'code': 0,
            'data': {'columns': columns, 'rows': data_rows, 'row_count': len(data_rows), 'truncated': truncated},
        })
    except Exception as e:
        logger.exception('执行 SQL 失败: %s', conn_id)
        return JsonResponse({'code': 500, 'message': '执行失败：%s' % e}, status=500)
    finally:
        if conn:
            try:
                conn.close()
            except Exception:
                pass
