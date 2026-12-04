from contextlib import closing
'Version-verified native renderer adapter for an explicitly configured profile.'
from .connection import CDP
from pathlib import Path
import json, sys, uuid, hashlib, time, copy, sqlite3
from crb.codex.agent import view_state, state_turns, pending_request_reply, prepare_async_answer, edit_target, native_message_receipt, native_capacity_retry
from crb.codex.workbench import Workbench
from crb.codex.projects import project_id_map
from crb.codex.sidebar import native_thread_metadata
from .native_api import NativeAPI
from .local_services import LocalServices
from .bootstrap import initialize

class Bridge:
    connected = True
    queue_desktop = True
    supports_side_workbench = True
    native_sidebar = True
    actions = ['watch', 'attach_thread', 'send', 'steer', 'stop_turn', 'update_settings', 'update_permissions', 'edit_user_turn', 'edit_last_user_turn', 'resolve_request', 'answer_choice', 'question_control', 'native_read', 'native_action', 'project_create', 'project_rename', 'queue_edit', 'queue_delete', 'queue_send_now', 'load_older', 'rename_thread', 'archive', 'unarchive', 'mark_read', 'terminal_start', 'terminal_read', 'terminal_write', 'terminal_resize', 'terminal_close', 'file_read_text', 'file_write_text', 'attach_local_file', 'upload_asset_chunk', 'fetch_asset', 'new_thread', 'queue_reorder', 'queue_resume', 'fork_thread']

    def __init__(self, agent):
        self.agent = agent
        self.actions = list(type(self).actions) + ['project_delete', 'project_update_roots', 'move_project', 'continue_turn']
        self.c = CDP(agent.cfg)
        try:
            self._initialize(agent)
        except BaseException:
            self.c.close()
            raise

    def _initialize(self, agent):
        self.profile = self.c.profile
        self.codex_home = agent.home
        self.parent = ''
        self.direct_actions = self.actions
        self.results = {}
        self.requests = {}
        self.projects_pending = {}
        self.revisions = {}
        self.watch = {}
        initialize(self.c)
        retained_projects = self.c.eval('typeof __crbPanelProjects!=="undefined"')
        self.c.eval('globalThis.__crbPanelProjects??={};true')
        self.native = NativeAPI(self)
        self.local = LocalServices(self)
        self._catalog_cache = None
        self._models_until = 0
        self._children_cache = {}
        self.read_counts = {}
        self.journal = Path(agent.cfg['state_dir']).expanduser() / 'cdp-commands.sqlite'
        with closing(sqlite3.connect(self.journal)) as db, db:
            db.execute('CREATE TABLE IF NOT EXISTS commands (id TEXT PRIMARY KEY, fingerprint TEXT NOT NULL, result TEXT NOT NULL)')
            db.execute('CREATE TABLE IF NOT EXISTS pending_projects (id TEXT PRIMARY KEY, details TEXT NOT NULL)')
            self.projects_pending = {cid: json.loads(details) for cid, details in db.execute('SELECT id,details FROM pending_projects')}
            for cid, fingerprint, result in db.execute('SELECT id,fingerprint,result FROM commands'):
                self.results[cid] = (fingerprint, json.loads(result))
        self.identity = self.account_identity()
        if not retained_projects:
            self.retire_pending_projects()

    def remember_project(self, cid, details):
        self.projects_pending[cid] = details
        with closing(sqlite3.connect(self.journal)) as db, db:
            db.execute('INSERT OR REPLACE INTO pending_projects VALUES (?,?)', (cid, json.dumps(details)))

    def retire_pending_projects(self):
        for cid in list(self.projects_pending):
            if cid in self.results:
                result = {'ok': False, 'unknown': True, 'pendingNative': False, 'operationId': cid, 'error': '原 App 已重载，项目回执未确认；请核对项目列表，不会重复创建'}
                self.results[cid] = (self.results[cid][0], result)
                with closing(sqlite3.connect(self.journal)) as db, db:
                    db.execute('UPDATE commands SET result=? WHERE id=?', (json.dumps(result), cid))
        with closing(sqlite3.connect(self.journal)) as db, db:
            db.execute('DELETE FROM pending_projects')
        self.projects_pending.clear()
        self.requests.clear()

    def account_identity(self):
        value = self.c.eval('JSON.stringify(__crbAccessScope.get(__crbRequire("SPnB").chatGptAuthenticatedAccountId$))')
        return hashlib.sha256(str(value).encode()).hexdigest()

    def reconnect(self):
        old = self.c
        fresh = CDP(self.agent.cfg)
        try:
            initialize(fresh)
            self.c = fresh
            self.native = NativeAPI(self)
            identity = self.account_identity()
            if identity != self.identity:
                self.identity = identity
                self.local.states.clear()
                self.watch = {}
            self._catalog_cache = None
            self._models_until = 0
            self._children_cache.clear()
            from .local_services import CDPFeatures
            CDPFeatures(self.local).cache().invalidate()
            retained = self.c.eval('typeof __crbPanelProjects!=="undefined"')
            self.c.eval('globalThis.__crbPanelProjects??={};true')
            if not retained:
                self.retire_pending_projects()
        except Exception:
            self.c = old
            fresh.close()
            raise
        old.close()

    def call(self, name, *args):
        return self.c.eval('__crbManager[' + json.dumps(name) + '](...' + json.dumps(args) + ')')

    def rpc(self, method, params):
        if method.endswith(('/read', '/list')):
            self.read_counts[method] = self.read_counts.get(method, 0) + 1
        if method == 'thread/list':
            params = {'modelProviders': [], **params}
        return self.call('sendRequest', method, params)

    def service(self, name, method, *args):
        return self.c.eval('__crbRequire("GaA7").appServices[' + json.dumps(name) + '][' + json.dumps(method) + '](...' + json.dumps(args) + ')')

    def state(self, tid):
        archived = next((r.get('archived', False) for r in self.catalog()[0] if r['id'] == tid), False)
        s = self.call('getConversation', tid)
        if archived:
            if not self.call('hydrateArchivedThreadPreview', tid):
                raise ValueError('归档状态已变化，请刷新')
            s = self.call('getConversation', tid)
            if not s or 'turnHistory' not in s:
                raise ValueError('归档历史尚未就绪')
            if 'entitiesByKey' in s['turnHistory']:
                s['turnHistory'] = {'history': s['turnHistory']}
            return s
        if not s or s.get('threadRuntimeStatus', {}).get('type') == 'notLoaded':
            if not s:
                self.call('hydrateBackgroundThreads', [tid], {'includeTurns': True, 'refreshExisting': True})
            self.call('ensureConversationHistoryLoaded', tid, [], {'force': True})
            s = self.call('getConversation', tid)
        if not s or s.get('threadRuntimeStatus', {}).get('type') == 'notLoaded':
            raise ValueError('原 App 的对话历史尚未就绪，请稍后重试')
        if 'entitiesByKey' in s.get('turnHistory', {}):
            s['turnHistory'] = {'history': s['turnHistory']}
        return s

    def history(self, tid):
        return self.pages('thread/turns/list', dict(threadId=tid, itemsView='full', sortDirection='asc', limit=100))

    def catalog(self):
        if self._catalog_cache and self._catalog_cache[0] > time.monotonic():
            return copy.deepcopy(self._catalog_cache[1])
        native = []
        for archived in (False, True):
            for row in self.pages('thread/list', dict(limit=100, includeAttachedThreads=False, archived=archived)):
                native.append(dict(row, archived=archived))
        native = list({t['id']: t for t in native}.values())
        projects = self.service('projectCatalog', 'readLocalProjects')
        mapping = project_id_map(self.codex_home)
        membership = self.native.memberships()
        projectless = set(membership['projectless'])
        groups = {key[6:]: group['id'] for group in membership['groups'] for key in group['keys'] if key.startswith('local:')}
        for row in native:
            assignment = membership['assignments'].get(row['id'])
            if row['id'] in projectless:
                row['projectId'] = ''
            elif assignment and assignment.get('projectKind') == 'local':
                row['projectId'] = mapping.get(assignment['projectId'], assignment['projectId'])
            elif row['id'] in groups:
                row['projectId'] = mapping.get(groups[row['id']], groups[row['id']])

        def roots(v):
            for key in ('rootPaths', 'roots', 'paths'):
                if isinstance(v.get(key), list):
                    return v[key]
            return [v['path']] if v.get('path') else []
        result = ([dict(id=t['id'], title=t.get('name') or t.get('preview') or '未命名对话', cwd=t.get('cwd', ''), projectId=t.get('projectId') or '', project='', status=(t.get('status') or {}).get('type', 'notLoaded'), archived=t.get('archived', False), attachedToThreadId=t.get('attachedToThreadId'), owned=True) for t in native], [dict(id=mapping.get(k, k), desktopId=k, name=v['name'], roots=roots(v), path=v.get('path', '')) for k, v in projects.items()])
        summaries = {s['conversationId']: s for s in self.call('getCachedThreadSearchSnapshot').get('summaries', [])}
        metadata = {t['id']: t for t in native}
        self.local.paths = {t['id']: t['path'] for t in native if t.get('path')}
        for row in result[0]:
            summary = summaries.get(row['id'], {})
            original = metadata[row['id']]
            if 'hasUnreadTurn' in summary:
                row['unread'] = bool(summary['hasUnreadTurn'])
            row.update(updated_at=original.get('updatedAt'), created_at=original.get('createdAt'), model=original.get('model'), reasoningEffort=original.get('reasoningEffort'))
            row.update(native_thread_metadata(dict(native_source=json.dumps(original.get('source')), native_pinned=False, native_agent_path=original.get('agentPath'), native_agent_nickname=original.get('agentNickname'), native_agent_role=original.get('agentRole'), native_section=None)))
            project = next((p for p in result[1] if p['id'] == row['projectId']), None)
            row['projectName'] = project['name'] if project else '未分类'
        for position, project in enumerate(result[1]):
            project.update(position=position, threadCount=sum((1 for r in result[0] if r['projectId'] == project['id'] and (not r.get('isSubagent')) and (not r.get('attachedToThreadId')))))
        self._catalog_cache = (time.monotonic() + 5, result)
        return copy.deepcopy(result)

    def pages(self, method, params):
        rows = []
        cursor = None
        seen = set()
        for _ in range(100):
            page = self.rpc(method, dict(params, cursor=cursor))
            rows.extend(page['data'])
            cursor = page.get('nextCursor')
            if not cursor:
                return rows
            if cursor in seen:
                raise RuntimeError('原 App 返回了重复分页位置')
            seen.add(cursor)
        raise RuntimeError('目录超过当前读取上限，不能把截断结果当作完整目录')

    def send_native(self, tid, text, cid, attachments=None, steer=False):
        state = self.state(tid)
        expected = self.c.state.get('fixtureProvider')
        if expected and state.get('modelProvider') != expected:
            raise ValueError('隔离验收禁止向真实模型发送测试消息')
        active = next((t for t in reversed(state_turns(state)) if t.get('status') == 'inProgress'), None)
        uploaded, native = self.local.resolve_uploaded_inputs(tid, attachments or [])
        request = dict(threadId=tid, input=([dict(type='text', text=text, text_elements=[])] if text else []) + uploaded, clientUserMessageId=cid)
        if active and (not steer):
            message = self.local.make_queued_message(tid, cid, text, state, uploaded, native)
            queued = self.native.enqueue(tid, message)
            return {**queued, 'queued': queued.get('status') == 'queued', 'clientUserMessageId': cid}
        if active:
            self.rpc('turn/steer', dict(request, expectedTurnId=active['turnId']))
        else:
            self.call('startTurn', tid, dict(request=dict(request, turnTrigger='user'), context={'attachments': native}))
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            state = self.state(tid)
            receipt = native_message_receipt(state, cid) or native_message_receipt(state, cid, steering=True)
            if receipt:
                return dict(receipt, accepted=True)
            time.sleep(0.1)
        return dict(unknown=True, clientUserMessageId=cid, warning='尚未确认原 App 回执；请核对后再决定是否重发')

    def models(self):
        if time.monotonic() >= self._models_until:
            self.local.refresh_models()
            self._models_until = time.monotonic() + 30
        return copy.deepcopy(self.local.models)

    def queued(self, tid):
        script = (Path(__file__).parent / 'queue_snapshot.js').read_text(encoding='utf-8').replace('THREAD_ID', json.dumps(tid))
        deadline = time.monotonic() + 3
        while True:
            snapshot = self.c.eval(script)
            if snapshot['ready']:
                break
            if time.monotonic() >= deadline:
                raise RuntimeError('原 App 的发送队列尚未同步，请稍后重试')
            time.sleep(0.1)
        native = snapshot['messages']
        result = []
        for q in native:
            text = self.local.queue_message_text(q)
            result.append(dict(id=q['id'], text=text, clientUserMessageId=q.get('submissionOptions', {}).get('clientUserMessageId') or q['id'], status='queued', pausedReason=q.get('pausedReason'), canEdit=not q.get('preparation') and q.get('submission', {}).get('status') not in ('sending', 'outcome-unknown'), submission=q.get('submission'), attachments=[asset for entry in self.local.queue_message_paths(q) if (asset := self.local.register_asset(tid, entry['path'], entry['kind'], entry['name']))]))
        return result

    def snapshot(self, tid):
        s = self.state(tid)
        self.local.states[tid] = {'state': s}
        factory = lambda source, kind=None, name=None: self.local.register_asset(tid, source, kind, name)
        v = view_state(s, 0, True, asset_factory=factory)
        v['queuedMessages'] = self.queued(tid)
        v['requests'] += [r for r in self.requests.values() if r.get('threadId') == tid]
        v['pendingRequests'] = len(v['requests'])
        stable = {k: x for k, x in v.items() if k not in ('revision', 'updated')}
        sig = hashlib.sha256(json.dumps(stable, sort_keys=True).encode()).hexdigest()
        old = self.revisions.get(tid)
        rev = 1 if old is None else old[1] + (sig != old[0])
        self.revisions[tid] = (sig, rev)
        v['revision'] = rev
        v.update(canLoadHistory=True, canEditHistory=s.get('threadRuntimeStatus', {}).get('type') != 'active', projectId='')
        return v

    def dialogs(self):
        return self.c.eval('(()=>{if(typeof __crbModalSignal==="undefined")return [];return __crbAccessScope.get(__crbModalSignal).modals.filter(m=>m.ModalComponent===__crbRequire("ckvG").ProjectFolderConsentDialog).map(m=>({key:m.key,folders:m.props.folders,untrusted:!!m.props.explicitlyUntrusted}))})()')

    def poll_projects(self):
        for cid, p in list(self.projects_pending.items()):
            result = self.c.eval('__crbPanelProjects[' + json.dumps(cid) + ']')
            if result:
                terminal = {'ok': result.get('ok') is True, 'pendingNative': False, 'operationId': cid}
                if result.get('ok') is True:
                    self._catalog_cache = None
                    selected = next((x for x in self.catalog()[1] if x['name'] == p['name'] and x['roots'] == p['roots']), None)
                    terminal.update(project=selected)
                    if selected is None:
                        terminal.update(ok=False, error='原 App 已结束目录确认，未完成目标项目登记；请核对后再操作')
                else:
                    terminal['error'] = result.get('error') or '原 App 没有完成项目操作'
                if cid in self.results:
                    self.results[cid] = (self.results[cid][0], terminal)
                    with closing(sqlite3.connect(self.journal)) as db, db:
                        db.execute('UPDATE commands SET result=? WHERE id=?', (json.dumps(terminal), cid))
                self.requests = {k: v for k, v in self.requests.items() if v.get('projectCommand') != cid}
                with closing(sqlite3.connect(self.journal)) as db, db:
                    db.execute('DELETE FROM pending_projects WHERE id=?', (cid,))
                del self.projects_pending[cid]
                continue
            for dialog in self.dialogs():
                if not set(dialog['folders']).issubset(set(p['roots'])):
                    continue
                rid = 'cdp-folder-' + str(dialog['key']) + '-' + cid
                self.requests[rid] = dict(id=rid, method='mcpServer/elicitation/request', mode='form', turnId='', itemId='', serverName='Codex 项目目录确认', message=('以受限模式打开目录：' if dialog['untrusted'] else '信任以下项目目录后，Codex 可以读取、修改并执行其中的文件：') + '\n'.join(dialog['folders']), requestedSchema={'type': 'object', 'properties': {'confirmed': {'type': 'boolean', 'title': '我确认此目录的操作'}}, 'required': ['confirmed']}, projectCommand=cid, dialog=dialog, threadId=p['thread'])

    def execute(self, c):
        identity = self.account_identity()
        if identity != self.identity:
            raise ValueError('原 App 账号已变化，请刷新面板后重新操作')
        if c['action'] in ('watch', 'attach_thread', 'native_read', 'load_older', 'file_read_text', 'fetch_asset'):
            return {'ok': True, **(self.dispatch(c) or {})}
        cid = str(uuid.UUID(c['id']))
        fingerprint = hashlib.sha256(json.dumps([c.get('thread'), c['action'], c.get('text')], sort_keys=True).encode()).hexdigest()
        if cid in self.results:
            if self.results[cid][0] != fingerprint:
                raise ValueError('请求标识已被占用')
            return self.results[cid][1]
        self.results[cid] = (fingerprint, dict(ok=False, unknown=True, error='前次指令回执未确认，请核对后重试'))
        with closing(sqlite3.connect(self.journal)) as db, db:
            changed = db.execute('INSERT OR IGNORE INTO commands VALUES (?,?,?)', (cid, fingerprint, json.dumps(self.results[cid][1]))).rowcount
            if not changed:
                old = db.execute('SELECT fingerprint,result FROM commands WHERE id=?', (cid,)).fetchone()
                if old[0] != fingerprint:
                    raise ValueError('请求标识已被占用')
                return json.loads(old[1])
        try:
            result = self.dispatch(dict(c, id=cid))
            result = {'ok': True, **(result or {})}
            self.results[cid] = (fingerprint, result)
            with closing(sqlite3.connect(self.journal)) as db, db:
                db.execute('UPDATE commands SET result=? WHERE id=?', (json.dumps(result), cid))
            return result
        finally:
            self._catalog_cache = None

    def dispatch(self, c):
        action = c['action']
        tid = c.get('thread') or self.parent
        cid = c['id']
        p = json.loads(c.get('text') or '{}') if action not in ['send', 'steer', 'watch', 'attach_thread'] else {}
        if action == 'project_rename' and p.get('mode') == 'roots':
            action = 'project_update_roots'
        if action not in self.actions:
            raise ValueError('当前 CDP 连接未接入此操作')
        if action == 'new_thread':
            return self.native.new_thread(p, cid)
        rows, _ = self.catalog()
        global_action = action.startswith('project_') or (action in ('native_read', 'native_action') and p.get('operation') in ('sidebar', 'project_status')) or (action == 'native_action' and str(p.get('operation', '')).startswith('sidebar_')) or (action == 'resolve_request' and p.get('requestId') in self.requests)
        if not global_action and tid not in {r['id'] for r in rows}:
            raise ValueError('目标对话不属于当前 Codex 实例')
        if next((r for r in rows if r['id'] == tid), {}).get('archived') and action in ('send', 'steer', 'continue_turn', 'edit_user_turn', 'edit_last_user_turn', 'queue_send_now', 'queue_resume'):
            raise ValueError('请先取消归档，再继续对话')
        if action.startswith('terminal_'):
            return self.local.execute_terminal(action, p)
        if action == 'fork_thread':
            return self.native.fork(tid, p.get('environment', 'same-directory'), p.get('lastTurnId'))
        if action in ('file_read_text', 'file_write_text', 'attach_local_file', 'upload_asset_chunk', 'fetch_asset'):
            return self.local.file_action(action, tid, p)
        if action in ('rename_thread', 'archive', 'unarchive', 'mark_read'):
            args = {'threadId': tid, 'hostId': 'local'}
            if action == 'rename_thread':
                args['title'] = p.get('title') or p.get('name')
            elif action == 'mark_read':
                args['read'] = True
            else:
                if action == 'archive' and self.rpc('thread/read', {'threadId': tid})['thread'].get('status', {}).get('type') == 'active':
                    raise ValueError('运行中对话不能归档')
                args['archived'] = action == 'archive'
            return self.native.chat_action({'rename_thread': 'rename', 'mark_read': 'read'}.get(action, 'archive'), args)
        if action in ['watch', 'attach_thread']:
            self.watch[tid] = time.monotonic() + 10
            return {'threadId': tid}
        if action in ['send', 'steer']:
            text = c['text']
            try:
                envelope = json.loads(text)
            except (ValueError, TypeError):
                envelope = None
            attachments = []
            if isinstance(envelope, dict) and envelope.get('relayMessageVersion') == 1:
                text = envelope.get('text', '')
                attachments = envelope.get('attachments', [])
            if not isinstance(text, str) or len(text) > 32000 or (not (text.strip() or attachments)):
                raise ValueError('消息格式错误')
            if action == 'steer' and self.state(tid)['threadRuntimeStatus']['type'] != 'active':
                raise ValueError('当前没有运行中任务，请使用发送')
            return self.send_native(tid, text, cid, attachments, steer=action == 'steer')
        if action == 'stop_turn':
            if self.state(tid)['threadRuntimeStatus']['type'] != 'active':
                raise ValueError('没有正在运行的轮次')
            self.call('interruptConversation', tid, 'user-stop')
            return {}
        if action == 'continue_turn':
            state = self.state(tid)
            turns = state_turns(state)
            capacity = native_capacity_retry(state, turns, None)
            if self.c.state.get('fixtureProvider') and state.get('modelProvider') != self.c.state['fixtureProvider']:
                raise ValueError('只允许本地固定模型验收')
            if not turns or state.get('threadRuntimeStatus', {}).get('type') == 'active' or (not (turns[-1]['status'] == 'interrupted' or (capacity and capacity['canContinue']))):
                raise ValueError('没有可继续的任务')
            if p.get('turnId') and p['turnId'] != turns[-1]['turnId']:
                raise ValueError('任务已变化，请刷新')
            before = {t['turnId'] for t in turns}
            self.call('startTurn', tid, {'request': {'threadId': tid, 'input': [], 'clientUserMessageId': cid, 'turnTrigger': 'capacity_retry_manual' if capacity else 'resume_interrupted_task'}, 'context': {'inheritThreadSettings': True}})
            actual = next((t for t in state_turns(self.state(tid)) if t['turnId'] not in before), None)
            return {'resumed': bool(actual), 'turnId': actual['turnId'] if actual else None, 'unknown': not bool(actual)}
        if action == 'update_settings':
            model = p.get('model')
            effort = p.get('effort')
            tier = p.get('serviceTier')
            choice = next((x for x in self.models() if x['id'] == model), None)
            if not choice or effort not in [None] + [x['id'] for x in choice['efforts']] or tier not in [None] + [x['id'] for x in choice['serviceTiers']]:
                raise ValueError('模型设置无效')
            self.call('updateThreadSettingsForNextTurn', tid, {k: v for k, v in dict(model=model, effort=effort, serviceTier=tier).items() if v is not None})
            return {}
        if action == 'update_permissions':
            return self.permissions(tid, p)
        if action in ['edit_user_turn', 'edit_last_user_turn']:
            s = self.state(tid)
            turns = state_turns(s)
            if s['threadRuntimeStatus']['type'] == 'active' or self.queued(tid):
                raise ValueError('请先处理活动任务和发送队列')
            if action == 'edit_user_turn' and p.get('expectedLastTurnId') != turns[-1]['turnId']:
                raise ValueError('历史已更新，请刷新后编辑')
            target = next((i for t in turns if t['turnId'] == p.get('turnId') for i in t.get('items', []) if i.get('id') == p.get('itemId') and i.get('type') == 'userMessage'), None)
            texts = [x for x in (target or {}).get('content', []) if x.get('type') == 'text']
            if len(texts) != 1:
                raise ValueError('原 App 只允许编辑含单一文字段的消息')
            if p.get('originalText') is not None and p['originalText'] != texts[0]['text']:
                raise ValueError('原消息已变化')
            if not isinstance(p.get('text'), str) or not 0 < len(p['text'].strip()) <= 32000:
                raise ValueError('编辑内容无效')
            self.call('editLastUserTurn', tid, dict(turnId=p['turnId'], message=p['text'], allowEarlierMessages=action == 'edit_user_turn', clientUserMessageId=cid))
            return {'messageSent': True}
        if action == 'resolve_request':
            rid = p.get('requestId')
            if rid in self.requests:
                req = self.requests[rid]
                if p.get('method') != req['method'] or p.get('turnId'):
                    raise ValueError('目录确认请求已变化')
                response = p.get('response', {})
                accept = response.get('action') == 'accept'
                if response.get('action') not in ['accept', 'decline', 'cancel'] or (accept and response.get('content') != {'confirmed': True}):
                    raise ValueError('请明确确认目录操作')
                dialog = req['dialog']
                value = {'key': dialog['key'], 'folders': dialog['folders'], 'untrusted': dialog['untrusted']}
                self.c.eval('(()=>{const expected=' + json.dumps(value) + ';const m=__crbAccessScope.get(__crbModalSignal).modals.find(m=>m.key===expected.key&&m.ModalComponent===__crbRequire("ckvG").ProjectFolderConsentDialog);if(!m||JSON.stringify(m.props.folders)!==JSON.stringify(expected.folders)||!!m.props.explicitlyUntrusted!==expected.untrusted)throw Error("目录确认已失效");m.props.' + ('onConfirm' if accept else 'onClose') + '();return true})()')
                del self.requests[rid]
                return {'requestId': rid, 'confirmed': accept}
            s = self.state(tid)
            req = next((r for r in s['requests'] if str(r['id']) == rid), None)
            if not req or p.get('method') != req['method'] or str(p.get('turnId') or '') != str(req.get('params', {}).get('turnId') or ''):
                raise ValueError('该请求已处理或失效')
            _, _, answer = pending_request_reply(req['method'], req['params'], p)
            names = {'item/tool/requestUserInput': 'replyWithUserInputResponse', 'item/commandExecution/requestApproval': 'replyWithCommandExecutionApprovalDecision', 'item/fileChange/requestApproval': 'replyWithFileChangeApprovalDecision', 'item/permissions/requestApproval': 'replyWithPermissionsRequestApprovalResponse', 'mcpServer/elicitation/request': 'replyWithMcpServerElicitationResponse'}
            if req['method'] not in names:
                raise ValueError('此类请求尚未验收')
            self.call(names[req['method']], tid, req['id'], answer)
            return {'requestId': rid}
        if action == 'answer_choice':
            text, replies, turn = prepare_async_answer(self.state(tid), p)
            receipt = self.send_native(tid, text, cid, steer=True)
            return dict(receipt, questionUi={'status': 'awaiting-native-acceptance'})
        if action == 'question_control':
            s = self.state(tid)
            turn = next((t for t in state_turns(s) if t['turnId'] == p.get('turnId')), None)
            if not turn or p.get('operation') not in ['close', 'reopen', 'skip']:
                raise ValueError('问题操作无效')
            entity = next((k for k, v in s['turnHistory']['history']['entitiesByKey'].items() if v.get('turnId') == p['turnId']), None)
            key = dict(hostId='local', threadId=tid, entityKey=entity, itemId=p.get('questionId'))
            script = 'const k=' + json.dumps(key) + ';const m=__crbRequire("HAYt"),s=__crbAccessScope;const q=s.get(m.TH,k);if(!q)throw Error("提问已失效");'
            if p['operation'] == 'close':
                script += 'm.Hg(s,k);'
            elif p['operation'] == 'reopen':
                script += 'm.fe(s,k);'
            else:
                script += 'const a=s.get(m.Zb,{hostId:k.hostId,threadId:k.threadId});if(!a||JSON.stringify(a.questionIds)!==' + json.dumps(json.dumps(p.get('questionIds'), separators=(',', ':'))) + ')throw Error("问题分组已变化");m.N8(s,k,a.questionIds,"skip");'
            self.c.eval('(()=>{' + script + 'return true})()')
            return {'questionUi': {'status': 'applied'}}
        if action == 'project_create':
            root = str(Path(p.get('root', '')).resolve(strict=True))
            name = p.get('name')
            if not Path(root).is_absolute() or not Path(root).is_dir() or (not isinstance(name, str)) or (not 0 < len(name.strip()) <= 120):
                raise ValueError('项目名称或目录无效')
            if self.projects_pending:
                raise ValueError('先完成上一项目录确认')
            args = dict(appearance=None, initializeDefaultWorkspaceGitRepository=False, name=name, setActive=False, sources=[root])
            self.remember_project(cid, dict(roots=[root], name=name, thread=tid))
            self.c.eval('__crbRequire("GaA7").appServices.projects.createLocal(' + json.dumps(args) + ').then(value=>__crbPanelProjects[' + json.dumps(cid) + ']={ok:true,value},e=>__crbPanelProjects[' + json.dumps(cid) + ']={ok:false,error:String(e)});true')
            return dict(operationId=cid, registrationPending=True, pendingNative=True, warning='原 App 正在确认目录；请处理下方的目录信任请求，确认完成前项目尚未创建。')
        if action == 'project_rename':
            projects = self.service('projectCatalog', 'readLocalProjects')
            selected = next((x for x in self.catalog()[1] if x['id'] == p.get('projectId')), None)
            if not selected or selected['desktopId'] not in projects or (not isinstance(p.get('name'), str)) or (not p['name'].strip()):
                raise ValueError('项目或名称无效')
            self.service('projects', 'renameLocal', dict(projectId=selected['desktopId'], name=p['name'].strip()))
            return {}
        if action in ('project_delete', 'project_update_roots'):
            selected = next((x for x in self.catalog()[1] if x['id'] == p.get('projectId')), None)
            if not selected:
                raise ValueError('项目登记已变化')
            if action == 'project_delete':
                return self.native.remove_project(selected['desktopId'])
            roots = p.get('roots')
            expected = p.get('expectedRoots')
            current = self.service('projectCatalog', 'readLocalProjects').get(selected['desktopId'])
            if not isinstance(expected, list) or not current or current['rootPaths'] != expected:
                raise ValueError('项目目录已变化，请重新打开后修改')
            if not isinstance(roots, list) or len(roots) > 64:
                raise ValueError('项目目录无效')
            roots = list(dict.fromkeys((str(Path(x).resolve(strict=True)) for x in roots)))
            if not all((Path(x).is_dir() and Path(x).is_absolute() for x in roots)):
                raise ValueError('项目目录无效')
            if self.projects_pending:
                raise ValueError('先处理上一项目录确认')
            args = dict(projectId=selected['desktopId'], name=selected['name'], sources=roots)
            self.remember_project(cid, dict(roots=roots, name=selected['name'], thread=tid))
            self.c.eval('__crbRequire("GaA7").appServices.projects.editLocal(' + json.dumps(args) + ').then(value=>__crbPanelProjects[' + json.dumps(cid) + ']={ok:true,value},e=>__crbPanelProjects[' + json.dumps(cid) + ']={ok:false,error:String(e)});true')
            return dict(operationId=cid, pendingNative=True, registrationPending=True)
        if action == 'move_project':
            selected = next((x for x in self.catalog()[1] if x['id'] == p.get('projectId')), None)
            if p.get('projectId') and (not selected):
                raise ValueError('目标项目已变化')
            return self.native.move_project(tid, selected['desktopId'] if selected else None)
        if action in ('queue_resume', 'queue_reorder'):
            current = [q['id'] for q in self.queued(tid)]
            order = p.get('messageIds')
            if not isinstance(order, list) or len(order) != len(set(order)) or set(order) != set(current) or (action == 'queue_resume' and order != current):
                raise ValueError('队列已变化，请刷新')
            return self.native.queue_action('resume' if action == 'queue_resume' else 'reorder', tid, p)
        if action in ['queue_edit', 'queue_delete', 'queue_send_now']:
            q = next((x for x in self.queued(tid) if x['id'] == p.get('messageId')), None)
            if not q:
                raise ValueError('这条队列消息已发送或删除')
            if action == 'queue_send_now':
                if self.c.state.get('fixtureProvider') and self.state(tid).get('modelProvider') != self.c.state['fixtureProvider']:
                    raise ValueError('只允许本地固定模型验收')
                return self.native.queue_action('send_now', tid, p)
            if action == 'queue_edit' and (not isinstance(p.get('text'), str) or not 0 < len(p['text'].strip()) <= 32000):
                raise ValueError('队列文字无效')
            if not q['canEdit']:
                raise ValueError('该消息正在发送或回执未明，暂不可修改')
            return self.native.queue_action('edit' if action == 'queue_edit' else 'delete', tid, p)
        if action == 'load_older':
            page = self.rpc('thread/turns/list', dict(threadId=tid, itemsView='full', limit=min(10, max(1, int(p.get('limit', 5)))), cursor=p.get('cursor')))
            snap = {'id': tid, 'turns': [{**t, 'turnId': t['id']} for t in reversed(page['data'])], 'threadRuntimeStatus': {'type': 'idle'}}
            self.local.states[tid] = {'state': self.state(tid)}
            factory = lambda source, kind=None, name=None: self.local.register_asset(tid, source, kind, name)
            return dict(items=view_state(snap, 0, True, asset_factory=factory, full_history=True)['items'], nextCursor=page.get('nextCursor'))
        if action in ['native_read', 'native_action']:
            if p.get('operation') == 'project_status' and action == 'native_read':
                old = self.results.get(p.get('operationId'))
                if not old or old[1].get('operationId') != p.get('operationId'):
                    raise ValueError('项目操作不存在')
                return {**old[1], 'confirmations': [{k: v for k, v in req.items() if k != 'dialog'} for req in self.requests.values() if req.get('projectCommand') == p.get('operationId')]}
            if p.get('operation') == 'fork_status':
                old = self.results.get(p.get('commandId'), [None, {}])[1]
                if old.get('sourceThreadId') != tid or old.get('clientThreadId') != p.get('clientThreadId'):
                    raise ValueError('分支请求不匹配')
                return {**old, **self.native.fork_status(p['clientThreadId'])}
            if p.get('operation') == 'side_workbench':
                if next((r for r in rows if r['id'] == tid)).get('attachedToThreadId'):
                    raise ValueError('侧聊不能作为主聊')
                if p.get('parent') != tid:
                    raise ValueError('主聊标识错误')
                if p.get('op') == 'create':
                    args = dict(sourceConversationId=tid, sideConversation=True, attachToSource=True)
                    if self.c.state.get('fixtureProvider'):
                        args['config'] = {'model_provider': self.c.state['fixtureProvider']}
                    result = self.call('forkConversationFromLatest', args)
                    child = result['conversationId']
                    meta = self.rpc('thread/read', {'threadId': child})['thread']
                    if meta.get('attachedToThreadId') != tid:
                        raise ValueError('侧聊归属未确认')
                    self._children_cache.pop(tid, None)
                    return {'id': child}
                if p.get('op') == 'history' and p.get('target', tid) != tid:
                    self.watch[p['target']] = time.monotonic() + 10
                from crb.codex.native_features import NativeFeatures

                def search_files(payload):
                    result = self.agent.local_access.files({'action': 'search_content', 'payload': payload})
                    return {'rows': result.get('matches', []), 'truncated': result.get('truncated', False)}
                workbench = Workbench(self.rpc, lambda target, text: self.send_native(target, text, cid), search_files, NativeFeatures(self.local).review)
                return workbench.execute(tid, {r['id']: r['title'] for r in rows if not r.get('attachedToThreadId')}, self.state(tid)['cwd'], p, write=action == 'native_action')
            if p.get('operation') == 'sidebar':
                return self.local.native_execute(action, tid, p, cid)
            return self.local.native_execute(action, tid, p, cid)
        raise ValueError('该项操作尚未接入')

    def permissions(self, tid, p):
        if 'fullAccess' in p:
            if type(p['fullAccess']) is not bool:
                raise ValueError('权限设置无效')
            profile = ':danger-full-access' if p['fullAccess'] else ':workspace'
        else:
            profile = p.get('permissions') or p.get('profileId')
        choices = self.rpc('permissionProfile/list', {'cwd': self.state(tid).get('cwd'), 'limit': 100})['data']
        if not any((row['id'] == profile and row.get('allowed') is not False for row in choices)):
            raise ValueError('原 App 不允许该权限配置')
        settings = {'permissions': profile}
        for key, allowed in [('approvalPolicy', ('never', 'on-request', 'on-failure', 'untrusted')), ('approvalsReviewer', ('user', 'guardian_subagent'))]:
            if key in p:
                if p[key] not in allowed:
                    raise ValueError('审批设置无效')
                settings[key] = p[key]
        self.call('updateThreadPermissions', tid, settings)
        return {'permissions': profile}
