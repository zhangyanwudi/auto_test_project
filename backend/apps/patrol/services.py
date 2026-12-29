# -*- coding: utf-8 -*-
"""页面 AI 巡检工作台服务层。

职责：把 page_patrol 的探索/回放引擎包装成「会话 → 探索 → 回放验证 → 用例 → 修复 → 测试套」的业务流程。
引擎本身不在这里改动：探索仍走 engine.explore，回放仍走 engine.replay，方法库仍由 page_patrol.store 维护。

任务进度保存在内存（与 apps/case_gen/jobs.py 同一策略）：服务重启后进行中的任务丢失，
但已落盘的 requirements / plan / 用例表不受影响。
"""
import json
import os
import re
import shutil
import threading
import time
import uuid
import logging

from django.db import close_old_connections

logger = logging.getLogger('apps.patrol.services')
from django.utils import timezone

from apps.ai_helper import chat_store
from apps.ai_helper.gateway import call_agent_gateway
from apps.patrol import chat_events, precondition, file_store
from apps.patrol.models import ZPatrolSession
from page_patrol import assistant, description_flow, engine, store

_LOCK = threading.Lock()
_JOBS = {}
_MAX_JOBS = 50

REQUIREMENTS_DIR = assistant.REQUIREMENTS_DIR
PLANS_DIR = store.PLANS_DIR
PATROL_DIR = os.path.dirname(REQUIREMENTS_DIR)  # page_patrol 目录：cases / examples / library 都在其下

MAX_RETRY = 5          # 同一会话/用例最多补充描述次数
MAX_AI_ROUNDS = 3      # 单步 AI 重识别轮次（由引擎内部实现，这里只做展示口径）
_RETRY_CURRENT_PAGE_HINTS = {'按当前页面重新识别', '重新识别当前页面'}


def _is_retry_current_page(text):
    return (text or '').strip() in _RETRY_CURRENT_PAGE_HINTS


# ── 任务表 ────────────────────────────────────────────────────────────

def _prune_locked():
    if len(_JOBS) <= _MAX_JOBS:
        return
    finished = sorted((j for j in _JOBS.values() if j['status'] != 'running'),
                      key=lambda j: j['updated_at'])
    for j in finished[: len(_JOBS) - _MAX_JOBS]:
        _JOBS.pop(j['id'], None)


def new_job(kind, session_id=0, case_id=0):
    job_id = uuid.uuid4().hex
    now = time.time()
    with _LOCK:
        _JOBS[job_id] = {
            'id': job_id, 'kind': kind, 'session_id': session_id, 'case_id': case_id,
            'status': 'running', 'stage': '准备中', 'events': [],
            'result': None, 'error': None,
            'created_at': now, 'updated_at': now,
        }
        _prune_locked()
    if session_id:
        # 不清空会话历史事件：续探/修复要保留前面对话与已完成的步骤（工作台按对话展示）
        ZPatrolSession.objects.filter(pk=session_id).update(job_id=job_id)
    return job_id


_EVENT_CAP = 300


def _persist_events(session_id, event=None, reset=False):
    """把事件追加到会话记录，供后端重启/页面刷新后回看；不写入任何业务数据。"""
    try:
        rows = ZPatrolSession.objects.filter(pk=session_id)
        if reset:
            rows.update(events='[]')
            return
        if event is None:
            return
        session = rows.only('events').first()
        if session is None:
            return
        try:
            items = json.loads(session.events or '[]')
        except ValueError:
            items = []
        items.append(event)
        if len(items) > _EVENT_CAP:
            items = items[-_EVENT_CAP:]
        rows.update(events=json.dumps(items, ensure_ascii=False))
    except Exception:  # noqa: BLE001 - 持久化失败不影响任务
        logger.debug('事件持久化失败：%s', session_id, exc_info=True)


def emit(job_id, event):
    """写入一条事件。event 至少含 type；其余字段原样透传给前端。

    event_id 用于事件去重；ts 只用于时间排序，不作为消息唯一标识。
    """
    with _LOCK:
        job = _JOBS.get(job_id)
        if job is None:
            return
        event = chat_events.with_event_id(event)
        event.setdefault('ts', int(time.time() * 1000))
        job['events'].append(event)
        job['updated_at'] = time.time()
        sid = job.get('session_id')
    if sid:
        _persist_events(sid, event)


def update_job(job_id, **fields):
    with _LOCK:
        job = _JOBS.get(job_id)
        if job is None:
            return
        job.update(fields)
        job['updated_at'] = time.time()


def reconcile_session(session):
    """会话收敛：状态为 exploring 但其任务已不在内存（进程重启或任务被清理）时，改为 failed。

    前端只靠内存任务的事件判断进度；任务一丢，会话却仍是 exploring，页面会一直显示「进行中」。
    收敛后写明原因，所有读取会话的地方拿到的都是一致的结果。返回是否发生了变更。
    """
    if session.status != 'exploring' or not session.job_id:
        return False
    job = job_snapshot(session.job_id)
    if job is not None and job.get('status') != 'failed':
        return False  # 任务仍在运行，不动
    if job is not None:
        # 任务线程已异常结束，但会话行未同步（运行器只更新了 job）
        reason = job.get('error') or '任务异常结束'
    else:
        reason = '任务已中断（服务可能已重启），请在对话中继续描述以重试'
    session.status = 'failed'
    session.error = _keep_error(reason)
    session.job_id = ''
    session.save(update_fields=['status', 'error', 'job_id', 'update_time'])
    return True


def clear_session_jobs(session_id):
    """清空该会话所有内存任务的事件（清空对话时调用）。

    _JOBS 中的事件是轮询的数据源；只清数据库不清这里，清空后前端仍会用旧 job_id 把历史带回来。
    任务本身保留（状态不变），只丢弃已展示过的事件，避免历史重新出现。
    """
    with _LOCK:
        for job in _JOBS.values():
            if job.get('session_id') == session_id:
                job['events'] = []
                job['updated_at'] = time.time()


def job_snapshot(job_id):
    with _LOCK:
        job = _JOBS.get(job_id)
        if job is None:
            return None
        return {
            'id': job['id'], 'kind': job['kind'], 'status': job['status'],
            'stage': job['stage'], 'events': list(job['events']),
            'result': job['result'], 'error': job['error'],
            'session_id': job['session_id'], 'case_id': job['case_id'],
        }


def _spawn(target, *args):
    def runner():
        try:
            target(*args)
        except Exception as e:  # noqa: BLE001 - 任务线程必须兜住所有异常
            logger.exception('巡检任务 %s 失败：%s', args[0], e)
            update_job(args[0], status='failed', error=str(e), stage='失败')
            emit(args[0], {'type': 'error', 'message': str(e)})
        finally:
            close_old_connections()

    t = threading.Thread(target=runner, daemon=True)
    t.start()


# ── 描述与规格文件 ────────────────────────────────────────────────────

def _spec_path(name):
    return os.path.join(REQUIREMENTS_DIR, f'{name}.md')


def _plan_path(name):
    return os.path.join(PLANS_DIR, f'{name}.json')


def _temp_plan_path(name):
    """修复用的临时预期 JSON：从正式计划复制，修复与回放都走它，确认生成用例时才替换正式计划。"""
    return os.path.join(PLANS_DIR, f'{name}.repair.json')


def _temp_spec_path(name):
    return os.path.join(REQUIREMENTS_DIR, f'{name}.repair.md')


def session_verification_state(session):
    """由计划状态校准会话验证态，兼容旧记录中 code=2 曾被错误标为 verified 的情况。"""
    status = session.status
    if status == 'awaiting_confirm':
        return status, False
    if status not in ('verified', 'ready') or not session.case_name:
        return status, bool(session.verify_ok and status == 'verified')
    temp = _temp_plan_path(session.case_name)
    path = temp if os.path.isfile(temp) else _plan_path(session.case_name)
    if not os.path.isfile(path):
        return 'failed', False
    try:
        plan_status = store.load_plan(path).get('status')
    except Exception:  # noqa: BLE001 - plan 文件损坏时不能放行生成
        return 'failed', False
    if plan_status == 'awaiting_confirm':
        return 'awaiting_confirm', False
    if plan_status != 'ready':
        return 'failed', False
    return status, bool(session.verify_ok or status == 'ready')


def _reset_plan_write_confirmation(plan_path):
    """工作台每次新探索/修复都撤销计划文件里的旧写入授权；必须由本轮用户确认。"""
    if not plan_path or not os.path.isfile(plan_path):
        return
    plan = store.load_plan(plan_path)
    if plan.get('write_confirmed'):
        plan['write_confirmed'] = False
        store.save_plan(plan_path, plan)


def _ensure_repair_copy(name):
    """准备修复用的临时副本。已存在则沿用（继续上次未完成的修复），不覆盖。

    返回 (spec_path, plan_path, 是否新建)。
    """
    official_plan, official_spec = _plan_path(name), _spec_path(name)
    tmp_plan, tmp_spec = _temp_plan_path(name), _temp_spec_path(name)
    created = False
    if not os.path.isfile(tmp_plan) and os.path.isfile(official_plan):
        shutil.copyfile(official_plan, tmp_plan)
        created = True
    if not os.path.isfile(tmp_spec) and os.path.isfile(official_spec):
        shutil.copyfile(official_spec, tmp_spec)
        created = True
    return tmp_spec, tmp_plan, created


def _drop_repair_copy(name):
    for path in (_temp_plan_path(name), _temp_spec_path(name)):
        if os.path.isfile(path):
            try:
                os.remove(path)
            except OSError:
                logger.exception('删除临时修复文件失败：%s', path)
    # 修复确认的临时记录一并清掉
    for path in (_temp_plan_path(name), _temp_spec_path(name)):
        pend = path + '.pending'
        if os.path.isfile(pend):
            try:
                os.remove(pend)
            except OSError:
                logger.exception('删除待确认记录失败：%s', pend)


# ── 修复前的确认（描述不明确时先问用户）────────────────────────────────

_CONFIRM_REPLY_RE = re.compile(r'^\s*(确认|确定|对|是|是的|没错|可以|yes|y|ok)\s*[。.!！]?\s*$', re.I)


def _is_confirm_reply(text):
    """用户是否在回复「确认」。"""
    return bool(_CONFIRM_REPLY_RE.match(text or ''))


# ── 对话上下文（页面上的对话就是提交给 AI 的内容）──────────────────────
#
# 规则（页面巡检方案 6.6）：页面展示的对话与提交给 AI 的上下文是同一份数据。
# 超出上下文长度时，从最新一条往前截取；清空页面对话即清空上下文，之后不带历史。
# 消息结构与截取规则统一走 apps.ai_helper.chat_store（与 AI 助手共用一份实现）。
# 上限与 AI 助手保持一致：50 条 / 50000 字，改一处两边同时生效。
CHAT_MAX_MESSAGES = chat_store.DEFAULT_MAX_MESSAGES
CHAT_MAX_CHARS = chat_store.DEFAULT_MAX_CHARS


def load_chat(session):
    """会话的对话消息列表：[{id?, role, content, ts}]。role 为 user / assistant。"""
    return chat_store.load_json_list(session.chat)


def save_chat(session, messages):
    session.chat = chat_store.dump_json_list(messages)
    session.save(update_fields=['chat', 'update_time'])


def append_chat(session, role, content, ts=None):
    """追加一条对话消息并落库；返回这条消息（含 ts），便于事件与上下文用同一个时间戳去重。"""
    messages = load_chat(session)
    msg = chat_store.make_message(role, content, ts=ts)
    msg['id'] = uuid.uuid4().hex
    messages.append(msg)
    messages = chat_store.trim_messages(messages, CHAT_MAX_MESSAGES, CHAT_MAX_CHARS)
    save_chat(session, messages)
    return msg


def _emit_chat(job_id, session, role, content, event_type=None, **extra):
    """落库聊天消息并发出带同一 chat_id 的实时事件。"""
    msg = append_chat(session, role, content)
    event = chat_events.paired_chat_event(msg, event_type or role, content, **extra)
    emit(job_id, event)
    return msg


def chat_context(session):
    """提交给 AI 的上下文消息（去掉 ts 等展示字段）。"""
    return chat_store.to_context(load_chat(session))


def _pending_path(plan_path):
    return f'{plan_path}.pending'


def _save_pending(plan_path, target):
    """把待确认的修复目标记下来：用户下一条只回「确认」时按它执行。"""
    try:
        with open(_pending_path(plan_path), 'w', encoding='utf-8') as f:
            json.dump(target, f, ensure_ascii=False)
    except OSError:
        logger.exception('记录待确认的修复目标失败：%s', plan_path)


def _load_pending(plan_path):
    path = _pending_path(plan_path)
    if not os.path.isfile(path):
        return None
    try:
        with open(path, encoding='utf-8') as f:
            data = json.load(f)
        return data if isinstance(data, dict) and data.get('seq') else None
    except (OSError, ValueError):
        return None


def _clear_pending(plan_path):
    path = _pending_path(plan_path)
    if os.path.isfile(path):
        try:
            os.remove(path)
        except OSError:
            logger.exception('清除待确认记录失败：%s', path)


# ── 拆解结果确认（拆解后先给用户看，确认了才探索）──────────────────────

def _decomp_path(session_id):
    return os.path.join(REQUIREMENTS_DIR, f'.session_{session_id}.decompose.json')


def _save_decomp(session_id, name, steps):
    """暂存本次拆解结果：用户下一条回「确认」时直接按它探索，不重新拆解。"""
    try:
        os.makedirs(REQUIREMENTS_DIR, exist_ok=True)
        with open(_decomp_path(session_id), 'w', encoding='utf-8') as f:
            json.dump({'name': name, 'steps': steps}, f, ensure_ascii=False)
    except OSError:
        logger.exception('暂存拆解结果失败：会话 %s', session_id)


def _load_decomp(session_id):
    path = _decomp_path(session_id)
    if not os.path.isfile(path):
        return None
    try:
        with open(path, encoding='utf-8') as f:
            data = json.load(f)
        if isinstance(data, dict) and data.get('name') and isinstance(data.get('steps'), list):
            return data
    except (OSError, ValueError):
        logger.debug('读取暂存拆解结果失败：会话 %s', session_id, exc_info=True)
    return None


def _clear_decomp(session_id):
    path = _decomp_path(session_id)
    if os.path.isfile(path):
        try:
            os.remove(path)
        except OSError:
            logger.exception('清除暂存拆解结果失败：%s', path)


def precheck(job_id, project, headless=True):
    """项目前置条件检查。未就绪时把任务置为失败并返回 False；无需检查的项目直接返回 True。"""
    if not precondition.needs_check(project):
        return True
    emit(job_id, {'type': 'stage', 'text': f'检查前置条件（{project}）…'})
    res = precondition.check(project, headless=headless)
    emit(job_id, {'type': 'stage', 'text': res.message})
    if not res.ok:
        update_job(job_id, status='failed', stage='前置条件未就绪', error=res.message)
    return res.ok


def _session_precheck(job_id, session, project=None):
    """自然语言意图已理解后再检查项目环境；失败时同步收敛会话状态。"""
    update_job(job_id, stage='前置条件检查')
    if precheck(job_id, project if project is not None else session.project):
        return True
    session.status = 'failed'
    session.error = '前置条件未就绪'
    session.save(update_fields=['status', 'error', 'update_time'])
    return False


def _project_of_case(case):
    """用例所属项目：取来源会话的项目。来源会话不存在时返回空串（不做前置检查）。"""
    if not case.session_id:
        return ''
    return ZPatrolSession.objects.filter(pk=case.session_id).values_list('project', flat=True).first() or ''


def prepare_project(project):
    """单独执行一次前置条件检查（不探索、不回放），供工作台的「检查前置条件」按钮使用。"""
    job_id = new_job('prepare')
    _spawn(_prepare_worker, job_id, project)
    return job_id


def _prepare_worker(job_id, project):
    update_job(job_id, stage='检查前置条件')
    if precheck(job_id, project):
        update_job(job_id, status='done', stage='已就绪', result={'ready': True})


def start_repair(session_id, case_id, supplement=None, image_paths=None):
    """在工作台会话中修复一个用例。

    修复全程使用从正式预期 JSON 复制出的临时节点：回放、探索、验证都只动临时节点；
    用户确认后点「生成用例」才用临时节点替换正式预期 JSON，并删除临时节点。
    """
    job_id = new_job('repair', session_id=session_id, case_id=case_id)
    _spawn(_repair_session_worker, job_id, session_id, case_id, supplement, image_paths)
    return job_id


def _repair_reply(session, job_id, case_name, spec_path, failed_seq, reason='', fallback='', plan_path=None):
    """让 AI 结合对话上下文与当前用例，生成一句给用户看的修复说明，写回对话。

    对话区显示的就是这句 AI 回复；AI 不可用时退回 fallback（代码兜底文案），
    保证流程不因网关异常中断。
    """
    try:
        if spec_path and plan_path and os.path.isfile(plan_path):
            _, steps = engine.parse_plan_steps(spec_path, store.load_plan(plan_path), allow_empty=True)
        else:
            _, steps = engine.parse_spec(spec_path, allow_empty=True) if spec_path else ([], [])
    except (OSError, ValueError):
        steps = []
    rows = [{'seq': s.get('seq'), 'text': s.get('text')} for s in steps]
    try:
        messages = description_flow.repair_messages(
            chat_context(session), case_name, rows, failed_seq=failed_seq, reason=reason)
        reply, _confident = description_flow.parse_repair_reply(call_agent_gateway(messages))
    except Exception as e:  # noqa: BLE001 - 网关异常不阻断修复流程
        logger.warning('AI 修复说明生成失败，使用兜底文案：%s', e)
        reply = fallback
    if reply:
        _emit_chat(job_id, session, 'assistant', reply)
    return reply


def _repair_session_worker(job_id, session_id, case_id, supplement, image_paths=None):
    image_paths = list(image_paths or [])
    session = ZPatrolSession.objects.get(pk=session_id)
    case = file_store.get_case(file_store.case_key(session.case_name)) if session.case_name else None
    if case is None:
        session.status = 'failed'
        session.error = '用例文件不存在'
        session.save(update_fields=['status', 'error', 'update_time'])
        update_job(job_id, status='failed', error='用例文件不存在', stage='失败')
        return

    # 修复全程走临时副本：正式预期 JSON 不动，用户确认后由「生成用例」替换
    tmp_spec, tmp_plan, created = _ensure_repair_copy(case.name)
    _reset_plan_write_confirmation(tmp_plan)
    if created:
        emit(job_id, {'type': 'stage', 'text': '已复制正式节点为临时节点，后续修复只改临时节点'})

    session.case_id = case.id
    session.case_name = case.name
    session.plan_path = tmp_plan
    session.status = 'exploring'
    session.verify_ok = False
    session.error = ''
    session.save(update_fields=['case_id', 'case_name', 'plan_path', 'status', 'verify_ok', 'error', 'update_time'])
    # 用户这条进对话上下文；对话区显示的就是上下文内容
    if supplement:
        _emit_chat(job_id, session, 'user', supplement,
                   **({'images': image_paths} if image_paths else {}))

    # 先让 AI 理解「这条描述对应第几步」；需要澄清时直接结束，不启动浏览器前置检查。
    # 这样用户回复编号/补充说明时，不会先被前置条件流程打断。

    # （按「最近失败步」猜很容易把说明写到别的步骤上，改错位置的代价比多问一句大）
    pending = _load_pending(tmp_plan)
    confirmed_pending = pending if (pending and _is_confirm_reply(supplement)) else None
    retry_current_page = _is_retry_current_page(supplement)
    if confirmed_pending:
        # 用户已回「确认」：按上一条提问里定位到的步骤执行，不再重新解析、也不再次提问。
        target = {**confirmed_pending, 'confident': True}
    elif retry_current_page:
        # 这是明确的重试按钮意图，不是需要 AI 解释的自然语言修复描述。
        retry_seq, _failed_url = _last_failure(case)
        retry_seq = retry_seq or _first_unready_seq(case.name, spec_path=tmp_spec, plan_path=tmp_plan)
        try:
            _, retry_steps = engine.parse_plan_steps(tmp_spec, store.load_plan(tmp_plan), allow_empty=True)
        except Exception:  # noqa: BLE001
            retry_steps = []
        retry_step = next((step for step in retry_steps if step['seq'] == retry_seq), {})
        target = {'seq': retry_seq, 'step_text': retry_step.get('text'), 'change': None,
                  'confident': bool(retry_seq),
                  'question': '无法确定要重新识别的步骤，请指定步骤号。'}
    else:
        target = resolve_repair_target(case.name, supplement, spec_path=tmp_spec, plan_path=tmp_plan)
    if not target.get('confident'):
        question = target.get('question') or '请说明要修复第几步，以及改成什么。'
        # 只要定位到了步骤就记下来：用户回「确认」时按该步骤执行。
        if target.get('seq'):
            _save_pending(tmp_plan, {**target, 'supplement': supplement or ''})
        # 澄清也走对话：由 AI 结合用例说出它的理解并提问，而不是代码拼一句话
        _repair_reply(session, job_id, case.name, tmp_spec, target.get('seq'),
                      reason=question,
                      fallback=f'需要确认：{question}确认后我再开始修复，不会先改动临时节点。',
                      plan_path=tmp_plan)
        session.status = 'clarify'
        session.error = ''
        session.save(update_fields=['status', 'error', 'update_time'])
        update_job(job_id, status='done', stage='等待确认', result={'clarify': question})
        return

    _clear_pending(tmp_plan)
    seq = target.get('seq')
    # 用户回「确认」时用当初那条描述的原文改写，而不是「确认」两个字
    effective = (None if retry_current_page else
                 (target.get('supplement') or supplement) if confirmed_pending else supplement)
    change_pair = target.get('change')
    if seq is None:
        seq, _failed_url = _last_failure(case)
    seq = seq or _first_unready_seq(case.name, spec_path=tmp_spec, plan_path=tmp_plan)
    if not seq:
        session.status = 'failed'
        session.error = '未能确定失败步骤'
        session.save(update_fields=['status', 'error', 'update_time'])
        update_job(job_id, status='failed', error='未能确定失败步骤', stage='修复失败')
        return

    # 先把 AI 对修复目标的理解反馈给用户，再运行可能启动浏览器的前置检查。
    # 修复说明也走对话：由 AI 结合对话上下文与失败信息说明它打算怎么修
    hint = ''
    if change_pair and target.get('step_text'):
        hint = f'第 {seq} 步「{target["step_text"]}」，把「{change_pair[0]}」改为「{change_pair[1]}」'
    _repair_reply(session, job_id, case.name, tmp_spec, seq, reason=hint,
                  fallback=(f'第 {seq} 步及之后将在临时节点上重新探索'
                            if seq > 1 else '从第 1 步开始在临时节点上重新探索'),
                  plan_path=tmp_plan)
    emit(job_id, {'type': 'locate', 'seq': seq, 'text': f'第 {seq} 步及之后将在临时节点上重新探索'})
    if not _session_precheck(job_id, session, _project_of_case(case)):
        return
    if effective or change_pair:
        rewritten_steps, _reply = _rewrite_plan_suffix(
            case.name, tmp_spec, tmp_plan, seq,
            effective or supplement or f'把「{change_pair[0]}」改为「{change_pair[1]}」',
            hint_images=image_paths or None)
        emit(job_id, {'type': 'steps_reset', 'steps': [
            {'seq': i, 'text': text, 'status': 'pending'}
            for i, text in enumerate(rewritten_steps, 1)
        ]})
        emit(job_id, {'type': 'supplement', 'seq': seq, 'text': effective or supplement})

    try:
        plan = store.load_plan(tmp_plan)
        # 失败步及之后的节点从临时计划里删掉；回放前缀只走到失败步之前
        plan['nodes'] = [n for n in plan.get('nodes') or [] if n['seq'] < seq]
        # 截断后置 draft：ready 状态下 engine 会拒绝续接（要求改用 op replay）
        plan['status'] = 'draft'
        plan.pop('broken_seq', None)
        store.save_plan(tmp_plan, plan)

        stop_hb = threading.Event()

        def _heartbeat():
            while not stop_hb.wait(15):
                emit(job_id, {'type': 'stage', 'text': '仍在探索，请稍候…'})

        threading.Thread(target=_heartbeat, daemon=True).start()
        try:
            # 传临时计划与临时需求：先把已有节点回放到 seq 之前，再按说明探索该步
            exp = assistant.explore(case.name, {}, progress=_on_event(job_id), raw_progress=True,
                                    hint_images=image_paths or None,
                                    plan_path=tmp_plan, spec_path=tmp_spec)
        finally:
            stop_hb.set()
        emit(job_id, {'type': 'stage', 'text': exp['message']})
        if exp['code'] not in (0, 2):
            _emit_shot(job_id, exp['message'], *exp.get('log', []))
            raise RuntimeError(exp['message'])

        emit(job_id, {'type': 'stage', 'text': '整流程回放验证（临时节点）…'})
        rep = assistant.replay(case.name, {}, progress=_on_event(job_id), raw_progress=True,
                               plan_path=tmp_plan)
        emit(job_id, {'type': 'stage', 'text': rep['message']})
        if rep['code'] not in (0, 2):
            _emit_shot(job_id, rep['message'], *rep.get('log', []))
            raise RuntimeError(rep['message'])
    except Exception as e:  # noqa: BLE001 - 失败保留临时节点，供用户继续对话重试
        logger.exception('用例 %s 修复失败', case.name)
        # 正式预期 JSON 从未改动，无需回滚；临时节点保留，下次提交继续在它上面修复
        session.status = 'failed'
        session.error = _keep_error(str(e))
        session.save(update_fields=['status', 'error', 'update_time'])
        update_job(job_id, status='failed', error=str(e), stage='修复失败')
        return

    # 只有 replay code=0 才是完整验证；code=2 仅到达写入边界前，等用户确认后重新回放。
    verify_status, verify_ok, outcome = _verification_outcome(rep['code'])
    session.status = verify_status
    session.verify_ok = verify_ok
    session.error = ''
    session.save(update_fields=['status', 'verify_ok', 'error', 'update_time'])
    update_job(job_id, status='done', stage=outcome,
               result={'repaired': True, 'temp_plan': tmp_plan,
                       'replay': rep['code'], 'awaiting_confirm': not verify_ok and rep['code'] == 2})


_SHOT_RE = re.compile(r'失败截图[:：]\s*([^）)\s]+\.png)')


def _emit_shot(job_id, *texts):
    """从失败信息里提取截图路径，作为 shot 事件发给前端（对话框中展示）。只接受日志目录内的文件。"""
    from base_utils.logger_base import _log_dir
    for text in texts:
        m = _SHOT_RE.search(text or '')
        if not m:
            continue
        real = os.path.realpath(m.group(1))
        if os.path.isfile(real) and real.startswith(os.path.realpath(_log_dir) + os.sep):
            emit(job_id, {'type': 'shot', 'path': real,
                          'text': '失败现场截图（页面停留在失败时的状态）'})
            return True
    return False


def _keep_error(msg):
    """会话失败信息截断到 500 字，但保留末尾的截图路径，保证之后还能展示失败截图。"""
    msg = msg or ''
    m = _SHOT_RE.search(msg)
    if m and len(msg) > 500:
        return msg[:400] + f'（失败截图：{m.group(1)}）'
    return msg[:500]


def _verification_outcome(code):
    """把 replay 返回码映射为会话状态；code=2 仅代表写入边界前通过，不是完整验证。"""
    if code == 0:
        return 'verified', True, '完整流程执行及校验通过'
    if code == 2:
        return 'awaiting_confirm', False, '写入边界待确认；保存/提交尚未执行'
    return 'failed', False, '回放验证失败'


def _on_event(job_id):
    def cb(ev):
        if isinstance(ev, str):
            # assistant 会把事件格式化后再回调，这里兼容纯文本
            emit(job_id, {'type': 'stage', 'text': ev})
            return
        emit(job_id, {
            'type': 'step',
            'seq': ev.get('seq'),
            'kind': ev.get('kind', 'op'),
            'text': ev.get('text', ''),
            'status': ev.get('status'),
            'source': ev.get('source'),
            'method_id': ev.get('method_id'),
            'detail': ev.get('detail', ''),
        })
    return cb


# 用户补充说明里的步号与改写句式：「第 5 步…」「A」修改为「B」
_STEP_HINT_RE = re.compile(r'第\s*(\d+)\s*步')
_CHANGE_RE = re.compile(r'[「『]([^」』]+)[」』]\s*(?:修改为|改为|改成|换为|替换为)\s*[「『]([^」』]+)[」』]')


def _step_hint(text):
    """从补充说明里取用户指定的步骤号；没有则返回 None。"""
    m = _STEP_HINT_RE.search(text or '')
    return int(m.group(1)) if m else None


def _locate_by_change(name, supplement, spec_path=None, plan_path=None):
    """补充说明是「『旧』修改为『新』」时，定位到描述里点名的那一步（含旧文字）；找不到返回 None。

    用户经常只写「把点击『创建订单』修改为『发起合作』」而不写步号，
    这时应以该文字所在的步骤为修复起点，而不是退回「上次失败的第 17 步」。
    """
    m = _CHANGE_RE.search(supplement or '')
    if not m:
        return None
    old = m.group(1)
    try:
        resolved_spec = spec_path or _spec_path(name)
        if plan_path and os.path.isfile(plan_path):
            _, steps = engine.parse_plan_steps(resolved_spec, store.load_plan(plan_path), allow_empty=True)
        else:
            _, steps = engine.parse_spec(resolved_spec, allow_empty=True)
    except Exception:  # noqa: BLE001 - 解析失败按未定位处理
        return None
    for s in steps:
        if old in (s.get('text') or ''):
            return s['seq']
    return None


def _local_repair_target(steps, supplement):
    """本地规则定位（AI 不可用或输出不合规时的兜底），规则见 resolve_repair_target。"""
    def text_of(seq):
        s = next((x for x in steps if x['seq'] == seq), None)
        return (s.get('text') if s else None)

    change = _CHANGE_RE.search(supplement or '')
    pair = [change.group(1), change.group(2)] if change else None
    hint = _step_hint(supplement)

    if hint:
        t = text_of(hint)
        if t is None:
            return {'seq': None, 'confident': False,
                    'question': f'当前用例只有 {len(steps)} 步，没有第 {hint} 步。请确认要修复第几步？'}
        if pair and pair[0] not in t:
            return {'seq': hint, 'step_text': t, 'change': pair, 'confident': False,
                    'question': f'第 {hint} 步是「{t}」，其中没有「{pair[0]}」。'
                                f'是要把第 {hint} 步改成「{pair[1]}」吗？确认后开始修复。'}
        return {'seq': hint, 'step_text': t, 'change': pair, 'confident': True}

    if pair:
        hits = [x for x in steps if pair[0] in (x.get('text') or '')]
        if len(hits) == 1:
            return {'seq': hits[0]['seq'], 'step_text': hits[0]['text'], 'change': pair, 'confident': True}
        if len(hits) > 1:
            seqs = '、'.join(str(x['seq']) for x in hits)
            return {'seq': None, 'change': pair, 'confident': False,
                    'question': f'「{pair[0]}」出现在第 {seqs} 步，请说明要修复第几步（例如「第 {hits[0]["seq"]} 步」）。'}
        return {'seq': None, 'change': pair, 'confident': False,
                'question': f'当前用例里没有找到「{pair[0]}」。请说明要修复第几步，以及改成什么。'}

    return {'seq': None, 'confident': False,
            'question': '还需要知道要修复第几步。请补充，例如「第 5 步点击『创建订单』修改为『发起合作』」。'}


_REPAIR_TARGET_RULES = '''你是页面巡检用例的修复助手：把用户的一句修复说明，对应到当前用例的具体步骤。

只输出一个 JSON 对象，不得输出其它文字、代码块或解释：
{"seq": 步骤号（整数）, "old": "要替换的原文", "new": "替换后的新文字",
 "confident": true 或 false, "reason": "一句话理由", "question": "confident 为 false 时给用户的提问"}

必须遵守：
1. seq 必须是「当前用例步骤」里真实存在的步骤号，禁止编造、禁止超出范围。
2. old 必须是该步骤原文里**原样出现**的文字，不得改写、不得推测；步骤原文里没有这段文字就不要填。
3. 用户没写步号时，用描述里的界面文字在步骤列表中定位到唯一的那一步（注意：同一文字可能在多步出现，必须区分）。
4. 以下情况 confident 置 false，并在 question 里用一句话向用户确认：
   - 定位到多个步骤、找不到对应步骤、步号不存在；
   - 说明里没有给出可执行的新内容（只说「点不动」「改一下」，没说改成什么）。
   question 必须写明你的理解，例如「是要把第 5 步的『创建订单』改成『发起合作』吗？确认后开始修复」。
5. 用户只回复「确认」「是的」时，表示同意上一轮的定位结果。
6. 用户描述与步骤原文用词不一致但明显指同一件事时（如「下单按钮」对应「创建订单」），
   按语义对应到那一步，old 仍填步骤原文里的真实文字。

约定文件见末尾，作为背景约束；本次只需要输出上面的定位 JSON。'''

_REPAIR_TARGET_MAX_RETRY = 1


def _ai_repair_target(steps, supplement):
    """用 explore_model 理解修复描述 → 定位结果 dict。

    输出不合规时带着错误重试一次；仍不合规抛 ValueError，由调用方退回本地规则。
    """
    from apps.ai_helper.gateway import load_config
    from apps.case_govern.case_runner.explorer import _parse_decision

    rows = '\n'.join(f'{s["seq"]}. {s.get("text") or ""}' for s in steps)
    contract = ''
    try:
        with open(engine.CONTRACT_DOC, encoding='utf-8') as f:
            contract = f.read()
    except OSError:
        logger.warning('读取约定文件失败，按无约定继续定位：%s', engine.CONTRACT_DOC)
    system = _REPAIR_TARGET_RULES + ('\n\n===== 约定文件全文 =====\n' + contract if contract else '')
    user = f'## 当前用例步骤（共 {len(steps)} 步）\n{rows}\n\n## 用户描述\n{supplement or "（空）"}\n\n请输出定位 JSON。'
    messages = [{'role': 'system', 'content': system}, {'role': 'user', 'content': user}]

    last_err = ''
    for attempt in range(_REPAIR_TARGET_MAX_RETRY + 1):
        reply = call_agent_gateway(messages, model=load_config().get('explore_model') or None)
        obj = _parse_decision(reply)
        if obj is None:
            last_err = 'AI 输出不是合法 JSON'
        else:
            target, err = _check_ai_target(obj, steps)
            if target is not None:
                return target
            last_err = err
        if attempt < _REPAIR_TARGET_MAX_RETRY:
            messages = messages + [
                {'role': 'assistant', 'content': reply if isinstance(reply, str) else str(reply)},
                {'role': 'user', 'content': f'上一次输出不合规：{last_err}。请严格按格式重新输出一个 JSON 对象，'
                                            '字段只能是 seq、old、new、confident、reason、question。'},
            ]
    raise ValueError(last_err or 'AI 未能给出合规的定位结果')


def _check_ai_target(obj, steps):
    """校验 AI 的定位结果是否符合事实。返回 (target, 错误说明)。"""
    if not isinstance(obj, dict):
        return None, '输出不是 JSON 对象'
    try:
        seq = int(obj.get('seq'))
    except (TypeError, ValueError):
        return None, 'seq 不是整数'
    step = next((x for x in steps if x['seq'] == seq), None)
    if step is None:
        return None, f'第 {seq} 步不存在'
    text = step.get('text') or ''
    old = (obj.get('old') or '').strip()
    new = (obj.get('new') or '').strip()
    if old and old not in text:
        return None, f'第 {seq} 步原文「{text}」里没有「{old}」'
    confident = bool(obj.get('confident'))
    question = (obj.get('question') or '').strip()
    if confident and not (old or new):
        # 只说了改哪一步，没说改成什么：不可执行，转成提问
        return {'seq': seq, 'step_text': text, 'change': None, 'confident': False,
                'question': question or f'第 {seq} 步「{text}」要改成什么？请补充新的操作或文字。'}
    if not confident and not question:
        question = f'是要修复第 {seq} 步「{text}」吗？请确认，或说明具体怎么改。'
    return {'seq': seq, 'step_text': text,
            'change': [old, new] if old else None,
            'confident': confident, 'question': question}, ''


def _dropdown_repair_target(steps, supplement):
    """用户明确指出字段有下拉候选时，优先定位该字段并把输入意图改成选择意图。"""
    if not supplement or not any(word in supplement for word in _DROPDOWN_REPAIR_HINTS):
        return None
    hint = _step_hint(supplement)
    candidates = [s for s in steps if (hint is None or s.get('seq') == hint)
                  and s.get('target') and s['target'] in supplement]
    for step in candidates:
        core, _is_nav, _notes = engine._split_step_annotations(step.get('text') or '')
        match = re.match(r'^(录入|填写|输入)(?=「)', core)
        if match:
            return {'seq': step['seq'], 'step_text': step.get('text'),
                    'change': [match.group(1), '选择'], 'confident': True}
        if core.startswith('选择「'):
            return {'seq': step['seq'], 'step_text': step.get('text'),
                    'change': None, 'confident': True}
    return None


def resolve_repair_target(name, supplement, spec_path=None, plan_path=None):
    """解析「这条修复描述对应第几步」，供修复前向用户确认。

    先用 explore_model 理解描述（附约定文件全文约束），AI 不可用或输出不合规时退回本地规则。
    AI 输出一律过事实校验：步号必须存在、old 必须在步骤原文里原样出现。

    返回 dict：
      seq        定位到的步骤号（未定位到为 None）
      step_text  该步骤原文
      change     描述里的 [旧文字, 新文字]，没有则为 None
      confident  是否足以确定（False 表示需要向用户澄清）
      question   需要澄清时给用户看的一句话，直接作为助手提问
    """
    try:
        spec_path = spec_path or _spec_path(name)
        if plan_path and os.path.isfile(plan_path):
            _, steps = engine.parse_plan_steps(spec_path, store.load_plan(plan_path), allow_empty=True)
        else:
            _, steps = engine.parse_spec(spec_path, allow_empty=True)
    except Exception:  # noqa: BLE001 - 解析失败按未定位处理
        return {'seq': None, 'confident': False,
                'question': '读取当前用例步骤失败，请确认用例是否完整，或直接把要改的步骤原文发给我。'}
    if not steps:
        return {'seq': None, 'confident': False, 'question': '当前用例还没有可用步骤，无法定位修复位置。'}

    # “输入后弹出下拉、失焦值消失”是可确定的控件语义，不让模型在修复定位上再次猜。
    dropdown_target = _dropdown_repair_target(steps, supplement)
    if dropdown_target is not None:
        return dropdown_target

    try:
        return _ai_repair_target(steps, supplement)
    except Exception as e:  # noqa: BLE001 - AI 不可用/不合规时退回本地规则，不阻塞修复
        logger.warning('AI 解析修复描述失败，退回本地规则：%s', e)
        return _local_repair_target(steps, supplement)


_DROPDOWN_REPAIR_HINTS = ('下拉', '候选项', '下拉列表', '选项', '点选', '选中')


def _repair_dropdown_intent(step_text, supplement):
    """用户明确指出文本框需点选下拉候选时，把步骤动词确定性改为「选择」。"""
    if not supplement or not any(word in supplement for word in _DROPDOWN_REPAIR_HINTS):
        return step_text
    return re.sub(r'^(?:录入|填写|输入)(?=「)', '选择', step_text, count=1)


def _rewrite_plan_suffix(name, spec_path, plan_path, start_seq, instruction, hint_images=None):
    """按修复说明重建计划中的 start_seq 及后续步骤；requirements 只保留约定。"""
    if not spec_path or not os.path.isfile(spec_path):
        raise ValueError('找不到当前需求约定文件，无法重建修复步骤')
    if not plan_path or not os.path.isfile(plan_path):
        raise ValueError('找不到当前预期计划，无法重建修复步骤')
    plan = store.load_plan(plan_path)
    _page, current = engine.parse_plan_steps(spec_path, plan, allow_empty=True)
    if start_seq < 1 or start_seq > len(current) + 1:
        raise ValueError(f'修复起始步骤无效：第 {start_seq} 步，当前共 {len(current)} 步')

    prefix = [step['text'] for step in current if step['seq'] < start_seq]
    old_suffix = [step['text'] for step in current if step['seq'] >= start_seq]
    prefix_text = '\n'.join(f'{i}. {text}' for i, text in enumerate(prefix, 1)) or '（无）'
    old_suffix_text = '\n'.join(f'{i + start_seq}. {text}' for i, text in enumerate(old_suffix)) or '（无）'
    request = (
        f'用例：{name}\n'
        f'以下前缀步骤已经确认，必须原样保留，不要重复输出：\n{prefix_text}\n\n'
        f'从第 {start_seq} 步开始，用户要求重建后续步骤。\n'
        f'原后缀仅供理解，可按用户要求合并、拆分或删除：\n{old_suffix_text}\n\n'
        f'用户新的完整后缀要求：{instruction}\n\n'
        f'只输出替换后的后缀步骤，不要输出前缀；将每个独立页面动作拆成单独步骤，尤其将日期选择与保存/提交分开。'
    )
    _ai_name, suffix, reply = decompose(request, allow_empty=False, hint_images=hint_images)
    if not suffix:
        raise ValueError(f'AI 没有拆出修复后的步骤，请补充第 {start_seq} 步之后的完整操作')
    if set(prefix).intersection(suffix):
        raise ValueError('AI 将已确认的前置步骤重复放入修复后缀；请重试并只描述要替换的后续步骤')

    steps = prefix + suffix
    engine.parse_spec(spec_path, allow_empty=True, step_texts=steps)  # 用引擎语法校验重建后的步骤
    plan['steps'] = steps
    plan['nodes'] = [node for node in plan.get('nodes') or [] if node.get('seq', 0) < start_seq]
    plan['status'] = 'draft'
    plan.pop('pending_boundary', None)
    plan.pop('broken_seq', None)
    store.save_plan(plan_path, plan)
    return steps, reply



def _apply_supplement(name, seq, supplement, spec_path=None, change=None):
    """把用户的补充说明并入第 seq 步的描述，后续 AI 能读到。

    change: 已核对过的 [旧文字, 新文字]（来自 AI 定位或描述原文）。有值时直接替换该步里的旧文字，
    这样「『创建订单』改成『发起合作』」这类描述会改写步骤目标，而不是追加成一句附注。
    spec_path: 修复时传临时 spec，不污染正式需求文件。
    """
    path = spec_path or _spec_path(name)
    if not os.path.isfile(path) or (not supplement and not change):
        return
    pair = change if (change and len(change) == 2 and change[0]) else None
    if pair is None:
        m = _CHANGE_RE.search(supplement or '')
        pair = [m.group(1), m.group(2)] if m else None
    with open(path, encoding='utf-8') as f:
        lines = f.read().splitlines()
    pat = re.compile(r'^%d\.\s+(.*)$' % int(seq))
    for i, line in enumerate(lines):
        m = pat.match(line.strip())
        if m:
            body = m.group(1)
            core, is_nav, notes = engine._split_step_annotations(body)
            notes = [note for note in notes
                     if not _is_retry_current_page(note[len('（补充：'):-1])]
            if pair and pair[0] in core:
                core = core.replace(pair[0], pair[1], 1)
            elif supplement and not _is_retry_current_page(supplement):
                notes.append(f'（补充：{supplement.strip()}）')
            if supplement and not _is_retry_current_page(supplement):
                core = _repair_dropdown_intent(core, supplement)
            nav_suffix = '（导航）' if is_nav else ''
            lines[i] = f'{seq}. {core}{"".join(notes)}{nav_suffix}'
            break
    else:
        return
    with open(path, 'w', encoding='utf-8') as f:
        f.write('\n'.join(lines) + '\n')


def decompose(history, allow_empty=False, hint_images=None):
    """对话上下文 → (名称、步骤列表、回复)；需要视觉理解时把截图送给 explore_model。

    history: 消息列表 [{'role','content'}]，即页面上的对话内容。
    多轮规则由约定文件第 3.1 节决定；hint_images 是本轮附图的受控日志文件路径。
    """
    messages = description_flow.decompose_messages(history, hint_images=hint_images)
    model = None
    if hint_images:
        from apps.ai_helper.gateway import load_config
        model = load_config().get('explore_model') or None
    reply = call_agent_gateway(messages, model=model) if model else call_agent_gateway(messages)
    try:
        return description_flow.parse_decompose(reply, allow_empty=allow_empty)
    except ValueError as e:
        retry = messages + [
            {'role': 'assistant', 'content': reply if isinstance(reply, str) else str(reply)},
            {'role': 'user', 'content': f'上面的输出不合规：{e}。'
                                        '请重新输出一个 JSON 对象，steps 使用约定文件第 3.2 节的结构化动作对象，'
                                        '仅使用白名单 action 和字段，并遵守第 2 节缓存字段规则；不要增加其它文字。'},
        ]
        retry_reply = call_agent_gateway(retry, model=model) if model else call_agent_gateway(retry)
        return description_flow.parse_decompose(retry_reply, allow_empty=allow_empty)


def _parse_steps_of(name, steps):
    """把拆解出的操作列表解析成引擎步骤（含 seq/action/target），用于查方法库覆盖情况。"""
    try:
        _, parsed = engine.parse_spec_text(description_flow.build_spec(name, steps))
        return parsed
    except (ValueError, KeyError):
        logger.debug('解析拆解步骤失败：%s', name, exc_info=True)
        return []


def _library_covers(name, steps):
    """按第 5.3 节检查方法库能否覆盖全部步骤。返回 (是否完全支持, 缺失说明列表)。"""
    try:
        lib_key = engine.library_key(name)
    except ValueError:
        return False, ['用例名称不是三段，无法定位方法库']
    lib = store.load_library(*lib_key)
    scene_lib = store.load_scenes(lib_key[0])
    missing = []
    for s in steps:
        act = s.get('action') or 'click'
        hits = []
        for variant in engine.target_variants(s.get('target') or ''):
            for used in [act] + engine.same_category_actions(act):
                hits += store.candidates(lib, variant, used)
                if scene_lib is not None:
                    for sc in scene_lib.get('scenes', []):
                        hits += store.scene_candidates(sc, variant, used)
            if hits:
                break
        if not hits:
            missing.append(f'第 {s.get("seq")} 步「{s.get("text") or s.get("target")}」')
    return (not missing), missing


# ── 探索 ──────────────────────────────────────────────────────────────

def start_explore(session_id, description=None, seq=None, supplement=None, image_paths=None):
    """启动探索。description 有值走首次解析；否则走断点续探（seq 为失败步）。

    image_paths: 用户补充的截图路径列表，随 AI 提问一起发送。
    """
    job_id = new_job('explore', session_id=session_id)
    _spawn(_explore_worker, job_id, session_id, description, seq, supplement, image_paths)
    return job_id


def _spec_steps(spec_path, plan_path=None):
    """从计划读取步骤；兼容旧 requirements 内嵌步骤，并剥离重试按钮提示。"""
    if not os.path.isfile(spec_path):
        return []
    try:
        if plan_path and os.path.isfile(plan_path):
            plan = store.load_plan(plan_path)
            _page, steps = engine.parse_plan_steps(spec_path, plan, allow_empty=True)
        else:
            _page, steps = engine.parse_spec(spec_path, allow_empty=True)
        return [step['text'] for step in steps]
    except (OSError, ValueError):
        logger.warning('解析步骤文件失败：%s', spec_path, exc_info=True)
        return []


def _is_append(session, description, seq, tmp_plan):
    """约定 5.5：临时状态下已有成功节点，且没有失败步号的续探参数时，新描述一律追加到末尾。"""
    if seq:
        return False
    plan = store.load_plan(tmp_plan) if tmp_plan and os.path.isfile(tmp_plan) else {}
    return bool(plan.get('nodes'))


def _failed_seq_of(res):
    """从回放结果的消息/日志中解析失败步号（「节点 N」或「步骤 N」）；解析不到返回 None。"""
    for text in [res.get('message', '')] + list(res.get('log') or []):
        m = re.search(r'(?:节点|步骤)\s*(\d+)', text or '')
        if m:
            return int(m.group(1))
    return None


def _explore_worker(job_id, session_id, description, seq, supplement, image_paths=None):
    image_paths = list(image_paths or [])
    session = ZPatrolSession.objects.get(pk=session_id)
    # 修复会话：续探与回放都走临时节点，不动正式预期 JSON
    tmp_spec = tmp_plan = None
    if session.case_id and session.case_name:
        tmp_spec, tmp_plan, _created = _ensure_repair_copy(session.case_name)
    # 已有拆解结果的会话（修复会话，或探索中途失败后用户继续说明）：提交的文字一律按补充说明处理，
    # 不重新拆解描述，否则会覆盖已成功的步骤与预期 JSON。要完全重来请在工作台点「新建对话」。
    # 工作文件：修复会话用临时副本，其余（未生成用例的探索会话）直接用会话自己的 plan/spec
    work_plan = tmp_plan or session.plan_path
    work_spec = tmp_spec or session.spec_path
    _reset_plan_write_confirmation(work_plan)
    pending_target = _load_pending(work_plan) if work_plan else None
    confirmed_target = pending_target if (pending_target and _is_confirm_reply(supplement or description)) else None
    repair_effective = supplement or description or ''
    append_mode = bool(session.case_name) and bool(description) and \
        _is_append(session, description, seq, work_plan)
    repair_understanding = False
    repair_change = None
    if append_mode:
        # 新描述是在现有流程之后追加步骤：保留原描述，后面按新增步骤拆解、接在末尾探索
        pass
    elif (session.case_id or session.case_name) and description:
        supplement = supplement or description
        description = None
        repair_understanding = True
    elif (session.case_id or session.case_name) and supplement:
        # UI 的快捷「重新识别」操作已明确步骤；其他自然语言补充先由 AI 定位/澄清。
        if not _is_retry_current_page(supplement):
            repair_understanding = True
        else:
            seq = _step_hint(supplement) or seq
    session.status = 'exploring'
    session.verify_ok = False
    session.error = ''
    session.save(update_fields=['status', 'verify_ok', 'error', 'update_time'])
    # 用户这条先进对话并立即显示：否则前置条件检查等过程事件会排在用户描述前面，顺序不对
    user_text = supplement or description
    if user_text:
        _emit_chat(job_id, session, 'user', user_text,
                   **({'images': image_paths} if image_paths else {}))
    if repair_understanding:
        if confirmed_target:
            # 临时探索会话也复用待确认目标；收到「确认」时按原修复说明继续，不再从空上下文重新定位。
            target = {**confirmed_target, 'confident': True}
            repair_effective = confirmed_target.get('supplement') or supplement or description or ''
        else:
            target = resolve_repair_target(session.case_name, supplement,
                                           spec_path=work_spec, plan_path=work_plan)
        if not target.get('confident'):
            question = target.get('question') or '请说明要修复第几步，以及希望如何调整。'
            if target.get('seq') and work_plan:
                original = (pending_target or {}).get('supplement')
                combined = '\n'.join(x for x in (original, supplement, description) if x)
                _save_pending(work_plan, {**target, 'supplement': combined})
            _emit_chat(job_id, session, 'assistant', question)
            session.status = 'clarify'
            session.error = ''
            session.save(update_fields=['status', 'error', 'update_time'])
            update_job(job_id, status='done', stage='等待用户补充', result={'clarify': question})
            return
        if work_plan:
            _clear_pending(work_plan)
        seq = target.get('seq') or seq
        repair_change = target.get('change')
    ts = None
    prechecked = False

    logger.info('探索分支：append_mode=%s case_name=%s case_id=%s seq=%s description=%s',
                append_mode, session.case_name, session.case_id, seq, bool(description))
    append_old_steps = append_new_steps = None
    if append_mode:
        # 先理解新增描述；有歧义时先澄清，不启动前置检查或浏览器。
        append_old_steps = _spec_steps(work_spec, work_plan)
        kept_text = '\n'.join(f'{i}. {t}' for i, t in enumerate(append_old_steps, 1)) or '（无）'
        request = (f'已保留的步骤（已验证，不要重复输出）：\n{kept_text}\n\n'
                   f'本次描述（从第 {len(append_old_steps) + 1} 步起修复或追加）：\n{description}\n\n'
                   f'只输出从第 {len(append_old_steps) + 1} 步开始的新步骤，不要重复已保留的步骤。')
        update_job(job_id, stage='AI 理解新增描述')
        _ai_name, append_new_steps, reply = decompose(request, allow_empty=True, hint_images=image_paths or None)
        if reply:
            _emit_chat(job_id, session, 'assistant', reply)
        else:
            emit(job_id, {'type': 'assistant', 'text': '（AI 未给出说明）'})
        if not append_new_steps:
            session.status = 'clarify'
            session.error = ''
            session.save(update_fields=['status', 'error', 'update_time'])
            update_job(job_id, status='done', stage='等待用户补充', result={'chat': True})
            return
        if not _session_precheck(job_id, session):
            return
        prechecked = True

    if append_mode:
        # AI 已理解新增步骤并通过前置条件后，再回放已完成的前缀。通过则保留全部；
        # 若前缀回放失败，再针对实际失败点修正新步骤。
        update_job(job_id, stage='回放已有步骤')
        emit(job_id, {'type': 'stage', 'text': '先回放已成功的步骤…'})
        pre = assistant.replay(session.case_name, {}, progress=_on_event(job_id), raw_progress=True,
                               plan_path=work_plan)
        emit(job_id, {'type': 'stage', 'text': pre['message']})
        if pre['code'] in (0, 2):
            # 追加前缀已回放通过：保留所有旧节点，但将已完成状态降为 draft，
            # 使 engine.explore 能从新增步骤继续，而不是把 ready 计划当作重跑拒绝。
            plan = store.load_plan(work_plan)
            if plan.get('status') == 'ready':
                plan['status'] = 'draft'
                store.save_plan(work_plan, plan)
            keep = len(_spec_steps(work_spec, work_plan))
        else:
            fail = _failed_seq_of(pre)
            if fail is None:
                _emit_shot(job_id, pre['message'], *pre.get('log', []))
                session.status = 'failed'
                session.error = _keep_error(pre['message'])
                session.save(update_fields=['status', 'error', 'update_time'])
                update_job(job_id, status='failed', error=pre['message'], stage='已有步骤回放未通过')
                return
            # 删除失败步及之后的节点，之前成功的步骤保留
            plan = store.load_plan(work_plan)
            plan['nodes'] = [n for n in plan.get('nodes') or [] if n['seq'] < fail]
            plan['status'] = 'draft'
            store.save_plan(work_plan, plan)
            keep = fail - 1
            emit(job_id, {'type': 'stage', 'text': f'第 {fail} 步回放不通过，已删除该步及之后的步骤，按新描述修复探索'})
        old_steps = _spec_steps(work_spec, work_plan)[:keep]
        new_steps = append_new_steps
        if keep < len(append_old_steps):
            # 旧前缀在真实回放中失败，已理解过的步骤基于旧前缀不再适用，重新按失败点后的前缀理解。
            update_job(job_id, stage='AI 修正追加步骤')
            kept_text = '\n'.join(f'{i}. {t}' for i, t in enumerate(old_steps, 1)) or '（无）'
            request = (f'已保留的步骤（已验证，不要重复输出）：\n{kept_text}\n\n'
                       f'本次描述（从第 {len(old_steps) + 1} 步起修复或追加）：\n{description}\n\n'
                       f'只输出从第 {len(old_steps) + 1} 步开始的新步骤，不要重复已保留的步骤。')
            _ai_name, new_steps, reply = decompose(request, allow_empty=True, hint_images=image_paths or None)
            if reply:
                _emit_chat(job_id, session, 'assistant', reply)
            if not new_steps:
                session.status = 'clarify'
                session.error = ''
                session.save(update_fields=['status', 'error', 'update_time'])
                update_job(job_id, status='done', stage='等待用户补充', result={'chat': True})
                return
        all_steps = old_steps + new_steps
        steps = all_steps
        name = session.case_name
        # 步骤只写入预期计划，不写入 requirements；正式 requirements 保持为约定文件。
        plan = store.load_plan(work_plan) if os.path.isfile(work_plan) else store.new_plan(name)
        plan['steps'] = all_steps
        plan['status'] = 'draft'
        store.save_plan(work_plan, plan)
        seq = len(old_steps) + 1
        emit(job_id, {'type': 'steps_reset', 'steps': [
            {'seq': i, 'text': st, 'status': 'pending'} for i, st in enumerate(all_steps, 1)
        ]})
        description = None
    if description:
        # 对话上下文 = 页面上的对话内容（用户这条已在上方记入）
        context = chat_context(session)
        # 拆解结果确认：用户回「确认」时，用上一轮保存的拆解列表直接开始探索，不重新拆解
        pending = _load_decomp(session_id)
        confirmed_decomp = bool(pending and _is_confirm_reply(description))
        if confirmed_decomp:
            reply = f'已确认，按上一轮拆出的 {len(pending["steps"])} 步开始回放与探索。'
            _emit_chat(job_id, session, 'assistant', reply)
            _clear_decomp(session_id)
            name, steps = pending['name'], pending['steps']
        else:
            update_job(job_id, stage='AI 拆解操作')
            # AI 拆解可能耗时数十秒：期间定时提示，避免界面看起来卡死
            stop_hb = threading.Event()

            def _heartbeat():
                while not stop_hb.wait(10):
                    emit(job_id, {'type': 'stage', 'text': 'AI 正在处理，请稍候…'})

            threading.Thread(target=_heartbeat, daemon=True).start()
            try:
                ai_name, steps, reply = decompose(context, allow_empty=True, hint_images=image_paths or None)
            finally:
                stop_hb.set()
            # AI 的自然语言回复就是对话里 AI 那一条
            if reply:
                _emit_chat(job_id, session, 'assistant', reply)
            else:
                emit(job_id, {'type': 'assistant', 'text': '（AI 未给出说明）'})
            if not steps:
                # 用户只是提问或描述不清：把对话停在等待用户补充
                session.status = 'clarify'
                session.error = ''
                session.save(update_fields=['status', 'error', 'update_time'])
                update_job(job_id, status='done', stage='等待用户补充', result={'chat': True})
                return
            # 首次描述保存为原始描述
            if not session.description:
                session.description = description
            # 用例名称优先用新对话时用户录入的名称；未录入（或不合三段格式）时才用 AI 拆解出的名称
            name = (session.name or '').strip()
            if not name or not re.match(r'^[^\s\-]+(?:--[^\s\-]+){2}$', name):
                name = ai_name
            # 拆解后按约定 5.3 分流：方法库完全覆盖就直接跑，缺方法才请用户确认
            parsed_steps = _parse_steps_of(name, steps)
            covered, missing = _library_covers(name, parsed_steps)
            emit(job_id, {'type': 'steps_reset', 'steps': [
                {'seq': i, 'text': s, 'status': 'pending'} for i, s in enumerate(steps, 1)
            ]})
            if not covered and not confirmed_decomp:
                _save_decomp(session_id, name, steps)
                ask = ('以下步骤还没有可用方法，需要我现场学习：' + '；'.join(missing[:8]) +
                       '。确认后我就按这个列表开始探索；要调整请直接告诉我怎么改。')
                _emit_chat(job_id, session, 'assistant', ask)
                session.status = 'clarify'
                session.error = ''
                session.save(update_fields=['status', 'description', 'error', 'update_time'])
                update_job(job_id, status='done', stage='等待确认拆解结果', result={'steps': steps})
                return
            # 只有 AI 已返回有效步骤且无需用户确认/用户已确认后，才运行可能启动浏览器的前置条件检查。
            if not _session_precheck(job_id, session):
                return
            prechecked = True
            if covered and not confirmed_decomp:
                note = '方法库已覆盖全部步骤，直接开始回放，不需要确认。'
                _emit_chat(job_id, session, 'assistant', note)
                session.save(update_fields=['description', 'update_time'])
                emit(job_id, {'type': 'stage', 'text': '方法库已覆盖全部步骤，直接开始回放，不需要确认。'})
                session.save(update_fields=['description', 'update_time'])

        # 缓存由受控运行逻辑处理；工作台拆解步骤只保存页面动作，不接受伪造的 cache 动作。
        steps = list(steps)
        content = description_flow.build_requirements(name)
        assistant.save_requirements(name, content, overwrite=True, auto=True)
        session.case_name = name
        session.spec_path = _spec_path(name)
        session.plan_path = _plan_path(name)
        _, parsed_plan_steps = engine.parse_spec_text(description_flow.build_spec(name, steps))
        plan = store.new_plan(name)
        plan['spec'] = session.spec_path
        plan['library'] = {'module': engine.library_key(name)[0], 'page': engine.library_key(name)[1]}
        plan['steps'] = [step['text'] for step in parsed_plan_steps]
        store.save_plan(session.plan_path, plan)
        session.name = session.name or description.splitlines()[0][:30]
        session.save(update_fields=['case_name', 'spec_path', 'plan_path', 'name', 'update_time'])
        emit(job_id, {'type': 'parsed', 'name': name, 'steps': steps,
                      'text': f'已拆解为 {len(steps)} 个步骤：{name}'})
    else:
        name = session.case_name
        # 修复会话：续探也走临时节点，不动正式预期 JSON
        if session.case_id:
            tmp_spec, tmp_plan, _created = _ensure_repair_copy(name)
            session.plan_path = tmp_plan
            session.save(update_fields=['plan_path', 'update_time'])
        repair_instruction = repair_effective if confirmed_target else supplement
        if repair_instruction and seq and not _is_retry_current_page(supplement):
            rewritten_steps, _reply = _rewrite_plan_suffix(
                name, work_spec, work_plan, seq, repair_instruction, hint_images=image_paths or None)
            emit(job_id, {'type': 'steps_reset', 'steps': [
                {'seq': i, 'text': text, 'status': 'pending'}
                for i, text in enumerate(rewritten_steps, 1)
            ]})
            emit(job_id, {'type': 'supplement', 'seq': seq, 'text': supplement})

    if not prechecked and not _session_precheck(job_id, session):
        return
    update_job(job_id, stage='探索页面')
    emit(job_id, {'type': 'stage', 'text': '开始探索页面，每完成一步会实时显示…'})
    # 带上本次时间戳：与缓存写入共用，页面录入值与缓存值保持一致
    res = assistant.explore(name, {'__ts__': ts} if ts else {}, progress=_on_event(job_id), raw_progress=True,
                            hint_images=image_paths or None,
                            plan_path=tmp_plan, spec_path=tmp_spec)
    emit(job_id, {'type': 'stage', 'text': res['message']})

    if res['code'] not in (0, 2):
        _emit_shot(job_id, res['message'], *res.get('log', []))
        session.status = 'failed'
        session.error = _keep_error(res['message'])
        session.save(update_fields=['status', 'error', 'update_time'])
        update_job(job_id, status='failed', error=res['message'], stage='探索失败', result=res)
        return

    # code=2 表示已到写入边界：节点尚未完整生成，必须等待用户确认后续接，
    # 此时不能调用 replay，否则会因 nodes 少于 spec 步骤数而误报“预期 JSON 未完成”。
    if res['code'] == 2:
        session.status = 'awaiting_confirm'
        session.verify_ok = False
        session.error = ''
        session.save(update_fields=['status', 'verify_ok', 'error', 'update_time'])
        update_job(job_id, status='done', stage='等待写入边界确认',
                   result={'explore': res['code'], 'message': res['message'],
                           'awaiting_confirm': True})
        return

    # code=0 才表示探索完整完成；之后再执行整流程回放验证。
    update_job(job_id, stage='整流程回放验证')
    emit(job_id, {'type': 'stage', 'text': '探索完成，开始整流程回放验证…'})
    replay = assistant.replay(name, {}, progress=_on_event(job_id), raw_progress=True)
    emit(job_id, {'type': 'stage', 'text': replay['message']})

    verify_status, verify_ok, outcome = _verification_outcome(replay['code'])
    if replay['code'] not in (0, 2):
        _emit_shot(job_id, replay['message'], *replay.get('log', []))
    session.verify_ok = verify_ok
    session.status = verify_status
    session.error = '' if replay['code'] in (0, 2) else _keep_error(replay['message'])
    session.save(update_fields=['verify_ok', 'status', 'error', 'update_time'])

    result = {'explore': res['code'], 'replay': replay['code'], 'message': replay['message'],
              'awaiting_confirm': replay['code'] == 2}
    update_job(job_id, status='done' if replay['code'] in (0, 2) else 'failed', stage=outcome,
               result=result, error=None if replay['code'] in (0, 2) else replay['message'])


def verify_session(session_id):
    """单独触发一次整流程回放；默认重置旧边界确认，写入边界前停下。"""
    session = ZPatrolSession.objects.get(pk=session_id)
    job_id = new_job('verify', session_id=session_id)
    _spawn(_verify_worker, job_id, session)
    return job_id


def _verify_worker(job_id, session):
    session.verify_ok = False
    session.status = 'exploring'
    session.error = ''
    session.save(update_fields=['verify_ok', 'status', 'error', 'update_time'])
    if not session.case_name:
        msg = '当前会话没有绑定用例，无法回放验证'
        session.status = 'failed'
        session.verify_ok = False
        session.error = msg
        session.save(update_fields=['status', 'verify_ok', 'error', 'update_time'])
        emit(job_id, {'type': 'stage', 'text': msg})
        update_job(job_id, status='failed', stage='无法验证', error=msg)
        return
    # 预期 JSON 不完整时不能回放：给出可执行的指引，而不是抛出引擎原始错误
    # 修复中的会话验证临时节点；临时节点存在就用它，否则用正式节点
    tmp_plan = _temp_plan_path(session.case_name)
    plan_path = tmp_plan if os.path.isfile(tmp_plan) else _plan_path(session.case_name)
    _reset_plan_write_confirmation(plan_path)
    if plan_path and os.path.isfile(plan_path):
        plan = store.load_plan(plan_path)
        nodes = len(plan.get('nodes') or [])
        try:
            _, steps = engine.parse_plan_steps(plan['spec'], plan, allow_empty=True)
        except Exception:  # noqa: BLE001 - 解析失败交给回放报错
            steps = []
        if steps and nodes < len(steps):
            msg = (f'预期 JSON 只有 {nodes}/{len(steps)} 步，需要先完成修复再验证：'
                   '请在下方描述问题与修复方式，提交后由 AI 补齐缺失步骤')
            session.status = 'failed'
            session.verify_ok = False
            session.error = msg
            session.save(update_fields=['status', 'verify_ok', 'error', 'update_time'])
            emit(job_id, {'type': 'stage', 'text': msg})
            update_job(job_id, status='failed', stage='计划未完成', error=msg)
            return
    if not _session_precheck(job_id, session):
        return
    update_job(job_id, stage='回放验证')
    res = assistant.replay(session.case_name, {}, progress=_on_event(job_id), raw_progress=True,
                           plan_path=plan_path)
    emit(job_id, {'type': 'stage', 'text': res['message']})
    verify_status, verify_ok, outcome = _verification_outcome(res['code'])
    if res['code'] not in (0, 2):
        _emit_shot(job_id, res['message'], *res.get('log', []))
    session.verify_ok = verify_ok
    session.status = verify_status
    session.error = '' if res['code'] in (0, 2) else _keep_error(res['message'])
    session.save(update_fields=['verify_ok', 'status', 'error', 'update_time'])
    update_job(job_id, status='done' if res['code'] in (0, 2) else 'failed', stage=outcome,
               result={'replay': res['code'], 'awaiting_confirm': res['code'] == 2},
               error=None if res['code'] in (0, 2) else res['message'])


def continue_after_boundary_confirmation(session_id):
    """用户确认写入边界后，从已通过的前缀继续执行保存及其后的结果校验。"""
    session = ZPatrolSession.objects.get(pk=session_id)
    status, _ = session_verification_state(session)
    if status != 'awaiting_confirm':
        raise ValueError('当前没有待确认的保存/提交边界')
    job_id = new_job('verify', session_id=session_id)
    _spawn(_continue_after_boundary_worker, job_id, session)
    return job_id


def _continue_after_boundary_worker(job_id, session):
    session.verify_ok = False
    session.status = 'exploring'
    session.error = ''
    session.save(update_fields=['verify_ok', 'status', 'error', 'update_time'])
    if not session.case_name:
        msg = '当前会话没有绑定用例，无法继续写入边界'
        session.status = 'failed'
        session.error = msg
        session.save(update_fields=['status', 'error', 'update_time'])
        update_job(job_id, status='failed', stage='无法执行', error=msg)
        return

    temp_plan = _temp_plan_path(session.case_name)
    plan_path = temp_plan if os.path.isfile(temp_plan) else _plan_path(session.case_name)
    spec_path = (_temp_spec_path(session.case_name)
                 if os.path.isfile(_temp_spec_path(session.case_name)) else _spec_path(session.case_name))
    try:
        plan = store.load_plan(plan_path)
        if plan.get('status') != 'awaiting_confirm':
            raise ValueError('计划当前没有待确认的写入边界；请先重新回放定位状态')
        _reset_plan_write_confirmation(plan_path)
        if not _session_precheck(job_id, session):
            return
        update_job(job_id, stage='执行已确认的写入边界与后续校验')
        emit(job_id, {'type': 'stage', 'text': '已确认：从通过的步骤继续，执行保存/提交并校验保存后的页面结果…'})
        # 使用当前请求的一次性确认：engine.explore 会回放已通过前缀，再执行边界及后续校验步骤。
        # 不再对整份计划做第二次 replay，避免重复点击保存/提交。
        result = assistant.explore(
            session.case_name, {}, progress=_on_event(job_id), raw_progress=True,
            plan_path=plan_path, spec_path=spec_path, confirm_boundary=True)
        emit(job_id, {'type': 'stage', 'text': result['message']})
        status, verify_ok, outcome = _verification_outcome(result['code'])
        if result['code'] not in (0, 2):
            _emit_shot(job_id, result['message'], *result.get('log', []))
        session.status = status
        session.verify_ok = verify_ok
        session.error = '' if result['code'] in (0, 2) else _keep_error(result['message'])
        session.save(update_fields=['status', 'verify_ok', 'error', 'update_time'])
        update_job(job_id, status='done' if result['code'] in (0, 2) else 'failed', stage=outcome,
                   result={'confirmed_continuation': True, 'explore': result['code'],
                           'awaiting_confirm': result['code'] == 2},
                   error=None if result['code'] in (0, 2) else result['message'])
    except Exception as e:  # noqa: BLE001 - 已执行写入后也必须如实报告校验失败
        logger.exception('会话 %s 确认写入边界后的续接失败', session.id)
        session.status = 'failed'
        session.verify_ok = False
        session.error = _keep_error(str(e))
        session.save(update_fields=['status', 'verify_ok', 'error', 'update_time'])
        update_job(job_id, status='failed', stage='写入后校验失败', error=str(e))


# ── 用例 ──────────────────────────────────────────────────────────────

def _backup_plan(name, version):
    """落版本备份，供回滚使用：plans/<name>.json.v<version>。"""
    src = _plan_path(name)
    if not os.path.isfile(src):
        return
    dst = f'{src}.v{version}'
    if not os.path.exists(dst):
        with open(src, encoding='utf-8') as f:
            content = f.read()
        with open(dst, 'w', encoding='utf-8') as f:
            f.write(content)


def generate_case(session_id, creator=''):
    """回放通过后才允许生成。修复会话在这里用临时节点替换正式节点（用户确认的落点）。"""
    session = ZPatrolSession.objects.get(pk=session_id)
    effective_status, fully_verified = session_verification_state(session)
    if not fully_verified or effective_status != 'verified':
        raise ValueError('整流程回放未通过；若停在写入边界，请先确认并完成保存后的校验')
    name = session.case_name
    module, page, _op = name.split('--')

    plan_path = _plan_path(name)
    tmp_plan, tmp_spec = _temp_plan_path(name), _temp_spec_path(name)
    repaired = os.path.isfile(tmp_plan)
    verified_plan_path = tmp_plan if repaired else plan_path
    if not os.path.isfile(verified_plan_path):
        raise ValueError('找不到已完整回放的计划，不能生成用例')
    verified_plan = store.load_plan(verified_plan_path)
    if verified_plan.get('status') != 'ready':
        raise ValueError('计划尚未完成完整回放（保存/提交边界未验证），不能生成用例')
    if repaired:
        # 用户确认后：临时节点覆盖正式预期 JSON，临时需求覆盖正式需求文件
        _backup_plan(name, 1)
        tmp = store.load_plan(tmp_plan)
        tmp['spec'] = _spec_path(name)
        store.save_plan(plan_path, tmp)
        if os.path.isfile(tmp_spec):
            shutil.copyfile(tmp_spec, _spec_path(name))

    assistant.gen_case(name, overwrite=True)

    # 只有生成用例才把预期 JSON 置为 ready（探索/回放通过仅为 draft）
    plan = store.load_plan(plan_path)
    store.mark_ready(plan)
    store.save_plan(plan_path, plan)
    # 用例定义只落在 cases/*.py + examples/*.json，不创建数据库用例记录。
    case = file_store.get_case(file_store.case_key(name))
    if case is None:
        raise ValueError('用例脚本生成失败')

    # 正式节点已替换，临时节点作废
    _drop_repair_copy(name)

    session.status = 'ready'
    session.plan_path = plan_path
    session.save(update_fields=['status', 'plan_path', 'update_time'])
    return case


def run_case(case_key, suite_id='', headless=True, confirm_effects=False):
    """从 page_patrol/cases 文件加载并执行单条用例，结果写入文件。"""
    resolved = file_store.resolve_case(case_key)
    if resolved is None:
        raise ValueError('用例文件不存在')
    _case, mod = resolved
    if getattr(mod, 'SAVE_ENABLED', False) and not confirm_effects:
        raise ValueError('该用例会产生真实业务变更，需先确认后执行')
    job_id = new_job('run', case_id=0)
    _spawn(_run_case_worker, job_id, case_key, suite_id, headless)
    return job_id


def _case_script_path(name):
    """case 脚本路径：优先「模块--页面--操作」，手工文件常用「模块-页面-操作」。"""
    for candidate in (name, name.replace('--', '-')):
        path = os.path.join(PATROL_DIR, 'cases', f'{candidate}.py')
        if os.path.isfile(path):
            return path
    return None


def _execute_module_case(case, job_id, headless=True):
    """module 执行器：按生成/手工的 case 脚本执行（与 CLI 的 page_patrol_task.py case 一致）。

    - 定义了 run_review 的用例（审核后台类）：走 patrol_core.run_review_case；
    - 其余：按模块 JSON 回放，遵守脚本里的 SAVE_ENABLED。
    """
    import importlib.util
    from page_patrol import patrol_core

    path = _case_script_path(case.name)
    if path is None:
        return False, f'未找到 case 脚本：cases/{case.name}.py', [], '', ''
    spec = importlib.util.spec_from_file_location(f'patrol_case_{case.id}', path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    if hasattr(mod, 'run_review'):
        emit(job_id, {'type': 'stage', 'text': '按审核流程执行（自定义脚本）'})
        events = []
        seq = {'v': 0}

        def on_step(step):
            seq['v'] += 1
            item = {
                'seq': seq['v'], 'text': step.get('text') or '',
                'status': step.get('status') or ('ok' if step.get('ok') else 'failed'),
                'detail': step.get('detail') or '',
            }
            events.append(item)
            emit(job_id, {'type': 'step', **item})

        code, message, events, screenshot = patrol_core.run_review_case(
            mod, headless=headless, on_step=on_step, return_details=True)
        return code == 0, message, events, '', screenshot

    json_path = getattr(mod, 'JSON_PATH_IN_EXAMPLES', '')
    if not json_path:
        return False, 'case 脚本未声明 JSON_PATH_IN_EXAMPLES，无法按模块 JSON 执行', [], '', ''
    base = patrol_core.load_json(os.path.join(PATROL_DIR, json_path))
    data = mod.build(base)
    plan_lines, errors = patrol_core.validate(data)
    if errors:
        return False, '校验失败：' + '；'.join(errors), [], '', ''

    # 与 CLI 一致：带接口监听与提交后业务校验（脚本未实现时为空）
    watch = getattr(mod, 'RESPONSE_WATCH', None)
    post = None
    if getattr(mod, 'SAVE_ENABLED', False) and hasattr(mod, 'make_post_check'):
        try:
            nickname, expect_type = mod.expected()
            post = mod.make_post_check(data, nickname, expect_type)
        except ValueError as e:
            return False, f'业务校验初始化失败：{e}', plan_lines, '', ''
    if watch:
        emit(job_id, {'type': 'stage', 'text': '已启用接口监听：' + '、'.join(watch)})

    # validate() 的 plan_lines 按页面/操作分组，不代表实际回放步骤数；
    # 弹窗里的步骤列表对应目标操作的 steps，计数也应使用同一数据源。
    try:
        chain, op_name = patrol_core.resolve(data, (data.get('run') or {}).get('target', ''))
        step_count = len((chain[-1][1].get('operations', {}).get(op_name, {}).get('steps') or [])) if op_name else len(plan_lines)
    except (ValueError, IndexError, TypeError):
        step_count = len(plan_lines)
    emit(job_id, {'type': 'stage', 'text': '按模块 JSON 执行（' + f'{step_count} 步）'})

    events = []
    seq = {'v': 0}

    def on_step(step):
        seq['v'] += 1
        item = {
            'seq': seq['v'],
            'text': (step.get('where') or '') + _describe_action(step.get('action'), step.get('label')),
            'status': 'ok' if step.get('ok') else 'failed',
            'detail': step.get('detail') or '',
        }
        events.append(item)
        emit(job_id, {'type': 'step', **item})

    # Case 可在 build(data) 中生成运行时上传文件（例如按共享缓存替换 Excel 占位符）；
    # 优先使用 case 提供的动态路径，兼容旧 case 时再回退到 UPLOAD_FILE_PATH。
    upload_path = (mod.upload_path(data) if callable(getattr(mod, 'upload_path', None))
                   else getattr(mod, 'UPLOAD_FILE_PATH', ''))
    rep = patrol_core.execute(
        data, upload_path=upload_path, headless=headless, post_check=post,
        response_watch=watch, on_step=on_step,
    )
    marker = rep.get('marker') or ''
    if rep['ok'] and hasattr(mod, 'on_success'):
        try:
            mod.on_success(marker, data)
            emit(job_id, {'type': 'stage', 'text': '用例成功回调执行完成'})
        except Exception as e:  # noqa: BLE001 - 回调失败须反馈，避免误认为用例后置处理已完成
            return False, f'用例已通过，但成功回调执行失败：{e}', events, marker, rep.get('screenshot') or ''
    message = '通过' if rep['ok'] else (rep.get('error') or '失败')
    return bool(rep['ok']), message, events, marker, rep.get('screenshot') or ''


_ACTION_TEXT = {'click': '点击', 'click_row': '点击行内', 'click_css': '点击', 'type': '录入',
                'select': '选择', 'upload': '上传', 'recognize': '识别', 'wait_filled': '等待填写',
                'pick_date': '选择日期', 'scroll': '滚动', 'press': '按键', 'wait': '等待',
                'select_first': '选择第一项', 'table_select': '表格选择', 'table_type': '表格录入',
                'table_upload': '表格上传', 'repeat': '循环'}


def _describe_action(action, label):
    return f'{_ACTION_TEXT.get(action, action or "")}「{label}」' if label else _ACTION_TEXT.get(action, action or '')


def _execute_case(case, job_id, headless=True):
    """按用例来源选择执行器。返回 (ok, message, events, marker)。"""
    if getattr(case, 'runner', 'plan') == 'module':
        return _execute_module_case(case, job_id, headless)
    events = []

    def on_event(ev):
        events.append(ev)
        emit(job_id, {
            'type': 'step', 'seq': ev.get('seq'), 'text': ev.get('text', ''),
            'status': ev.get('status'), 'source': ev.get('source'),
            'method_id': ev.get('method_id'), 'detail': ev.get('detail', ''),
        })

    res = assistant.replay(case.name, {}, headless=headless, progress=on_event, raw_progress=True)
    return res['code'] in (0, 2), res['message'], events, '', ''


def _run_case_worker(job_id, case_key, suite_id='', headless=True):
    case = file_store.get_case(case_key)
    if case is None:
        update_job(job_id, status='failed', error='用例文件不存在', stage='执行失败')
        return
    if not precheck(job_id, _project_of_case(case), headless=headless):
        return
    started = time.time()
    try:
        ok, message, events, _marker, screenshot = _execute_module_case(case, job_id, headless)
    except Exception as exc:  # noqa: BLE001 - 脚本导入/执行异常也要落成失败报告
        ok, message, events, screenshot = False, f'用例执行异常：{exc}', [], ''
    if not ok and not any(isinstance(item, dict) and item.get('status') == 'failed' for item in events):
        failed_step = {'seq': len(events) + 1, 'text': '执行失败', 'status': 'failed', 'detail': message}
        events.append(failed_step)
        emit(job_id, {'type': 'step', **failed_step})
    duration = int((time.time() - started) * 1000)
    status = 'passed' if ok else 'failed'
    row = {
        'id': uuid.uuid4().hex, 'case_key': case_key, 'suite_id': suite_id or '',
        'plan_version': 1, 'status': status, 'message': message[:500],
        'duration_ms': duration, 'detail': json.dumps(
            {'steps': events, 'screenshot': screenshot}, ensure_ascii=False),
        'create_time': store.now_str(),
    }
    file_store.append_run(case_key, row)
    emit(job_id, {'type': 'stage', 'text': message})
    update_job(job_id, status='done' if ok else 'failed', stage='通过' if ok else '失败',
               result={'status': status, 'duration_ms': duration}, error=None if ok else message)


def repair_case(case_key, supplement=None):
    """文件型用例不再执行数据库 plan 修复，直接编辑关联 JSON 后重新执行。"""
    if file_store.get_case(case_key) is None:
        raise ValueError('用例文件不存在')
    raise ValueError('文件型用例请在用例巡检页面编辑关联的数据 JSON，再重新执行')


def _repair_worker(job_id, case_id, supplement):
    raise RuntimeError('旧版数据库用例修复已停用；请编辑文件型用例关联的数据 JSON')
    case = file_store.get_case(str(case_id))
    if not precheck(job_id, _project_of_case(case)):
        return
    name = case.name
    case.status = 'repairing'
    case.save(update_fields=['status', 'update_time'])
    update_job(job_id, stage='回放定位失败步')
    emit(job_id, {'type': 'stage', 'text': '先回放一遍，定位第一个失败步骤…'})

    failed_seq = {'v': None}

    def locate(ev):
        if isinstance(ev, str):
            emit(job_id, {'type': 'stage', 'text': ev})
            return
        emit(job_id, {
            'type': 'step', 'seq': ev.get('seq'), 'text': ev.get('text', ''),
            'status': ev.get('status'), 'source': ev.get('source'),
            'method_id': ev.get('method_id'), 'detail': ev.get('detail', ''),
        })
        if ev.get('status') == 'failed' and failed_seq['v'] is None:
            failed_seq['v'] = ev.get('seq')

    res = assistant.replay(name, {}, progress=locate, raw_progress=True)
    # assistant 回调是格式化文本，拿不到结构化状态：从回放结果里解析失败节点
    if failed_seq['v'] is None:
        m = re.search(r'节点 (\d+) 不生效', res.get('message') or '')
        if m:
            failed_seq['v'] = int(m.group(1))
    if res['code'] in (0, 2) and failed_seq['v'] is None:
        case.status = 'active'
        case.save(update_fields=['status', 'update_time'])
        emit(job_id, {'type': 'stage', 'text': '回放通过，无需修复'})
        update_job(job_id, status='done', stage='无需修复', result={'repaired': False})
        return

    # 用户描述里写明的步号优先，其次回放实测的失败步，最后第一个未完成步骤
    seq = _step_hint(supplement) or failed_seq['v']
    if not seq:
        seq = _first_unready_seq(name)
    if not seq:
        case.status = 'broken'
        case.save(update_fields=['status', 'update_time'])
        update_job(job_id, status='failed', error='未能定位失败步骤', stage='修复失败')
        return

    emit(job_id, {'type': 'locate', 'seq': seq, 'text': f'第 {seq} 步失败，从该步重新探索'})

    # 修复会裁掉失败步之后的节点；先备份原 plan，失败时恢复，避免把可用版本改坏
    plan_path = _plan_path(name)
    spec_path = _spec_path(name)
    backup = plan_path + '.repair_bak'
    if os.path.isfile(plan_path):
        shutil.copyfile(plan_path, backup)

    def _restore():
        if os.path.isfile(backup):
            shutil.move(backup, plan_path)

    try:
        if supplement:
            rewritten_steps, _reply = _rewrite_plan_suffix(
                name, spec_path, plan_path, seq, supplement)
            emit(job_id, {'type': 'supplement', 'seq': seq, 'text': supplement})
        else:
            # 无新说明的显式重试：只清除失败及之后的执行节点，保留原步骤说明供重试使用。
            plan = store.load_plan(plan_path)
            plan['nodes'] = [n for n in plan.get('nodes') or [] if n['seq'] < seq]
            plan['steps'] = plan.get('steps') or []
            plan['status'] = 'draft'
            plan.pop('broken_seq', None)
            plan.pop('pending_boundary', None)
            store.save_plan(plan_path, plan)
        plan = store.load_plan(plan_path)
        emit(job_id, {'type': 'steps_reset', 'steps': [
            {'seq': i, 'text': item.get('text', '') if isinstance(item, dict) else str(item),
             'status': 'pending'} for i, item in enumerate(plan.get('steps') or [], 1)
        ]})

        update_job(job_id, stage='从失败步续探')
        # 探索期间单步可能调用 AI 数十秒，定时发心跳，避免看起来像卡住
        stop_hb = threading.Event()

        def _heartbeat():
            while not stop_hb.wait(15):
                emit(job_id, {'type': 'stage', 'text': '仍在探索，请稍候…'})

        threading.Thread(target=_heartbeat, daemon=True).start()
        try:
            exp = assistant.explore(name, {}, progress=_on_event(job_id), raw_progress=True,
                                    plan_path=plan_path, spec_path=spec_path)
        finally:
            stop_hb.set()
        emit(job_id, {'type': 'stage', 'text': exp['message']})
        if exp['code'] not in (0, 2):
            raise RuntimeError(exp['message'])

        update_job(job_id, stage='整流程回放验证')
        rep = assistant.replay(name, {}, progress=_on_event(job_id), raw_progress=True)
        emit(job_id, {'type': 'stage', 'text': rep['message']})
        if rep['code'] not in (0, 2):
            raise RuntimeError(rep['message'])
    except Exception as e:  # noqa: BLE001 - 修复失败要恢复原 plan，并把原因回显
        logger.exception('用例 %s 修复失败', case.name)
        _restore()
        case.status = 'broken'
        case.save(update_fields=['status', 'update_time'])
        update_job(job_id, status='failed', error=str(e), stage='修复失败')
        return

    # 通过：原地更新，版本 +1
    new_plan = store.load_plan(plan_path)
    if os.path.isfile(backup):
        os.remove(backup)
    _backup_plan(name, case.plan_version)
    case.plan_version += 1
    case.step_count = len(new_plan.get('nodes') or [])
    case.status = 'active'
    case.repair_count += 1
    case.last_repair_at = timezone.now()
    case.save()
    update_job(job_id, status='done', stage='修复完成',
               result={'repaired': True, 'version': case.plan_version})


def _last_failure(case):
    """文件型巡检历史中的最近失败记录 → (失败步骤序号, 页面 URL)。"""
    runs = file_store.get_runs(file_store.case_key(case.name))
    run = next((item for item in runs if item.get('status') == 'failed'), None)
    if run is None:
        return None, None
    try:
        detail = json.loads(run.get('detail') or '[]')
    except ValueError:
        detail = []
    steps = detail.get('steps') if isinstance(detail, dict) else detail
    seq = next((int(item['seq']) for item in (steps or [])
                if isinstance(item, dict) and item.get('status') == 'failed' and item.get('seq')), None)
    match = re.search(r'当前 URL：([^\s；，）]+)', run.get('message') or '')
    return seq, (match.group(1) if match else None)


def _first_unready_seq(name, spec_path=None, plan_path=None):
    plan = store.load_plan(plan_path or _plan_path(name))
    _, steps = engine.parse_plan_steps(spec_path or _spec_path(name), plan, allow_empty=True)
    done = {n['seq'] for n in plan.get('nodes') or []}
    for i in range(1, len(steps) + 1):
        if i not in done:
            return i
    return None


def rollback_case(case_key, version):
    raise ValueError('文件型用例没有数据库版本记录，请直接编辑关联的数据 JSON')


# ── 测试套 ────────────────────────────────────────────────────────────

def suite_detail(suite_id):
    suite = file_store.get_suite(suite_id)
    if suite is None:
        raise ValueError('测试套不存在')
    items = []
    for index, key in enumerate(suite.get('case_keys') or []):
        case = file_store.get_case(key)
        if case is not None:
            items.append({'case_key': key, 'sort_order': index, 'case': case})
    return suite, items


def save_suite_items(suite, case_keys):
    """整体覆盖套内 case_key 顺序并保存至文件。"""
    valid = []
    for key in case_keys:
        if file_store.get_case(str(key)) is None:
            raise ValueError(f'用例文件不存在：{key}')
        if str(key) not in valid:
            valid.append(str(key))
    suite['case_keys'] = valid
    file_store.save_suite(suite)


def validate_suite_for_execution(suite_id, confirm_effects=False):
    """校验测试套和其中的用例，并确认是否允许执行 SAVE_ENABLED 写入步骤。"""
    suite = file_store.get_suite(suite_id)
    if suite is None:
        raise ValueError('测试套不存在')
    case_keys = suite.get('case_keys') or []
    if not case_keys:
        raise ValueError(f'测试套「{suite.get("name") or suite_id}」没有用例')
    requires_confirmation = False
    for key in case_keys:
        resolved = file_store.resolve_case(str(key))
        if not resolved:
            raise ValueError(f'测试套「{suite.get("name") or suite_id}」引用的用例不存在：{key}')
        if getattr(resolved[1], 'SAVE_ENABLED', False):
            requires_confirmation = True
    if requires_confirmation and not confirm_effects:
        raise ValueError('该测试套包含 SAVE_ENABLED=True 的业务写入用例，需先授权后执行')
    return suite


def _execute_suite_cases(job_id, suite_id, headless=True):
    """同步执行测试套用例并写入现有巡检报告；页面与定时任务共用此执行核心。"""
    suite, items = suite_detail(suite_id)
    results = []
    failed = False
    for item in items:
        case = item['case']
        key = item['case_key']
        if failed and suite.get('stop_on_fail'):
            results.append({'case_key': key, 'name': case.name, 'status': 'skipped'})
            continue
        emit(job_id, {'type': 'suite-case-start', 'case_key': key,
                      'name': case.name, 'order': item['sort_order'] + 1})
        started = time.time()
        try:
            ok, message, events, _marker, screenshot = _execute_module_case(case, job_id, headless)
        except Exception as exc:  # noqa: BLE001 - 继续遵守测试套失败策略并保存失败详情
            ok, message, events, screenshot = False, f'用例执行异常：{exc}', [], ''
        if not ok and not any(isinstance(step, dict) and step.get('status') == 'failed' for step in events):
            failed_step = {'seq': len(events) + 1, 'text': '执行失败', 'status': 'failed', 'detail': message}
            events.append(failed_step)
            emit(job_id, {'type': 'step', **failed_step})
        duration = int((time.time() - started) * 1000)
        status = 'passed' if ok else 'failed'
        run_id = uuid.uuid4().hex
        file_store.append_run(key, {
            'id': run_id, 'case_key': key, 'suite_id': suite_id,
            'plan_version': 1, 'status': status, 'message': message[:500],
            'duration_ms': duration,
            'detail': json.dumps({'steps': events, 'screenshot': screenshot}, ensure_ascii=False),
            'create_time': store.now_str(),
        })
        results.append({
            'run_id': run_id, 'case_key': key, 'name': case.name,
            'status': status, 'message': message,
        })
        failed = failed or not ok
    emit(job_id, {'type': 'suite-done', 'results': results})
    return suite, results


def _suite_results_passed(results):
    return bool(results) and all(item.get('status') == 'passed' for item in results)


def run_suite(suite_id, headless=True, confirm_effects=False):
    """异步运行页面测试套，供巡检页面轮询进度。"""
    validate_suite_for_execution(suite_id, confirm_effects=confirm_effects)
    job_id = new_job('suite')
    _spawn(_run_suite_worker, job_id, suite_id, headless)
    return job_id


def run_suite_sync(suite_id, headless=True, confirm_effects=False):
    """同步运行页面测试套，供定时任务等待完成并获取结构化结果。"""
    suite = validate_suite_for_execution(suite_id, confirm_effects=confirm_effects)
    job_id = new_job('suite')
    try:
        _suite, results = _execute_suite_cases(job_id, suite_id, headless)
        passed = _suite_results_passed(results)
        result = {'results': results, 'status': 'passed' if passed else 'failed'}
        update_job(job_id, status='done', stage='完成', result=result)
        return {
            'job_id': job_id, 'suite_id': suite_id, 'suite_name': suite.get('name') or '',
            'success': passed, 'results': results,
        }
    except Exception as exc:  # noqa: BLE001 - 同步调用者需要拿到错误以落定时任务结果
        update_job(job_id, status='failed', stage='失败', error=str(exc))
        raise


def _run_suite_worker(job_id, suite_id, headless=True):
    try:
        _suite, results = _execute_suite_cases(job_id, suite_id, headless)
        passed = _suite_results_passed(results)
        result = {'results': results, 'status': 'passed' if passed else 'failed'}
        update_job(job_id, status='done', stage='完成', result=result)
    except Exception as exc:  # noqa: BLE001 - 线程异常也要收敛 job 状态
        logger.exception('巡检测试套 job 失败：%s', job_id)
        update_job(job_id, status='failed', stage='失败', error=str(exc))
        emit(job_id, {'type': 'error', 'message': str(exc)})
