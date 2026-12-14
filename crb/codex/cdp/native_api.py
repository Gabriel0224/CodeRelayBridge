"""Version-bound calls to the isolated App's own functions, not synthetic MCP calls.

The dispatcher itself is never invoked: doing so would invent a model tool request.
Only its original, side-effect-scoped helpers are retained from their real closures.
"""
import hashlib
import json
from pathlib import Path
import time
import uuid

def capture_function(cdp, expression, local_name, destination):

    def properties(oid):
        return cdp.call('Runtime.getProperties', {'objectId': oid, 'ownProperties': True})
    group = 'crb-native-helper-' + uuid.uuid4().hex
    try:
        function = cdp.call('Runtime.evaluate', {'expression': expression, 'objectGroup': group})['result']['objectId']
        scopes = next((item['value']['objectId'] for item in properties(function)['internalProperties'] if item['name'] == '[[Scopes]]'))
        for scope in properties(scopes)['result']:
            value = scope.get('value', {})
            if not value.get('objectId') or 'Global' in value.get('description', ''):
                continue
            for item in properties(value['objectId'])['result']:
                if item['name'] != local_name or item.get('value', {}).get('type') != 'function':
                    continue
                result = cdp.call('Runtime.callFunctionOn', {'objectId': item['value']['objectId'], 'functionDeclaration': 'function(){globalThis[' + json.dumps(destination) + ']=this;return true}', 'returnByValue': True})
                if result.get('exceptionDetails'):
                    raise RuntimeError('Original App helper could not be retained')
                return
    finally:
        try:
            cdp.call('Runtime.releaseObjectGroup', {'objectGroup': group})
        except (OSError, RuntimeError):
            pass
    raise RuntimeError('Original App helper changed: ' + local_name)

class NativeAPI:

    def __init__(self, bridge):
        self.bridge = bridge
        self.c = bridge.c
        if self.c.state.get('store_1209') is True:
            self._store_1209_helpers()
            return
        self.c.eval((Path(__file__).parent / 'native_module.js').read_text(encoding='utf-8'))
        self.module_sha256 = hashlib.sha256(self.c.eval('__crbRequire.m["mcZ1"].toString()').encode()).hexdigest()
        helpers = {'2d97edbdb9589029f11f5bb2e8ee1b98caf9c06e06dc3fb0bd830528d43f2910': {}, 'cf00a467ce483074203b65fc7fd69239ad92be99a1708d96e03deb83e703f027': {'t4': 't3'}}
        if self.module_sha256 not in helpers:
            raise RuntimeError('原 App 模块版本已变化，需先重新核验 CDP 适配')
        if self.c.eval('globalThis.__crbNativeHelperSHA===' + json.dumps(self.module_sha256) + '&&globalThis.__crbNativeHelperABI===2&&' + json.dumps(['tL', 'tv', 'tq', 't4', 'e8', 't8']) + '.every(n=>typeof globalThis["__crbNative_"+n]==="function")'):
            return
        for name in ('tL', 'tv', 'tq', 't4', 'e8', 't8'):
            capture_function(self.c, '__crbRequire("mcZ1").executeDynamicToolCallRequest', helpers[self.module_sha256].get(name, name), '__crbNative_' + name)
        if helpers[self.module_sha256]:
            self.c.eval('(()=>{const move=__crbNative_t4;globalThis.__crbNative_t4=(s,a)=>move(s,s.get(__crbRequire("r4QU").W),a);return true})()')
        self.c.eval('globalThis.__crbNativeHelperSHA=' + json.dumps(self.module_sha256) + ';globalThis.__crbNativeHelperABI=2;true')

    def _store_1209_helpers(self):
        from .store_1209 import NATIVE_HASH
        self.c.eval('Promise.all([992177,802355].map(i=>__crbRequire.e(i))).then(()=>true)')
        source = self.c.eval('Function.prototype.toString.call(__crbRequire.m["M2Hp"])')
        self.module_sha256 = hashlib.sha256(source.encode()).hexdigest()
        if self.module_sha256 != NATIVE_HASH:
            raise RuntimeError('Unexpected 26.1209 native module')
        names = {'tL': 'tH', 'tv': 'tP', 't4': 'ro', 'e8': 'ts', 't8': 'rs'}
        if self.c.eval('globalThis.__crbNativeHelperSHA===' + json.dumps(NATIVE_HASH) + '&&globalThis.__crbNativeHelperABI===3&&' + json.dumps(list(names)) + '.every(n=>typeof globalThis["__crbNative_"+n]==="function")'):
            return
        for name, local in names.items():
            capture_function(self.c, '__crbRequire("M2Hp").executeDynamicToolCallRequest', local, '__crbNative_' + name)
        self.c.eval('(()=>{const move=__crbNative_t4;globalThis.__crbNative_t4=(s,a)=>move(s,s.get(__crbRequire("r4QU").W),a);return true})()')
        self.c.eval('globalThis.__crbNativeHelperSHA=' + json.dumps(NATIVE_HASH) + ';globalThis.__crbNativeHelperABI=3;true')

    def helper(self, name, *args, scope_first=False, scope_object=False):
        if name not in ('tL', 'tv', 'tq', 't4', 'e8', 't8'):
            raise ValueError('Unknown native helper')
        values = json.dumps(args)
        prefix = 'const a=' + values + ';'
        if scope_first:
            prefix += 'a.unshift(__crbAccessScope);'
        if scope_object:
            prefix += 'a[0]={...a[0],scope:__crbAccessScope};'
        return self.c.eval('(()=>{' + prefix + 'return __crbNative_' + name + '(...a)})()')

    def projects(self):
        self.c.eval('__crbAccessScope.query.snapshot(__crbRequire("Wbxh").Mo,__crbRequire(globalThis.__crbNativeHelperABI===3?"meUz":"DBCl").Q2Y.LOCAL_PROJECTS).fetch().then(()=>true)')
        return {'schemaVersion': 2, 'projects': self.helper('tv', scope_first=True)}

    def sidebar(self):
        self.bridge.read_counts['desktop/sidebar'] = self.bridge.read_counts.get('desktop/sidebar', 0) + 1
        return self.helper('tL', {'limit': 1}, scope_object=True)

    def memberships(self):
        return self.c.eval('(()=>{const r=__crbRequire,s=__crbAccessScope,k=r(globalThis.__crbNativeHelperABI===3?"meUz":"DBCl").Q2Y;\n        return {assignments:r("Wbxh").F6(s.get,k.THREAD_PROJECT_ASSIGNMENTS)??{},\n          projectless:r("Wbxh").F6(s.get,k.PROJECTLESS_THREAD_IDS)??[],\n          groups:s.get(r(globalThis.__crbNativeHelperABI===3?"tCrR":"s6B0").VU).groups.map(g=>({id:g.projectId,keys:g.threadKeys}))};})()')

    def chat_action(self, operation, args):
        exports = {'archive': 'FW', 'rename': 'pR', 'read': 'o7', 'pin': 'HT'}
        if operation not in exports:
            raise ValueError('Unknown chat action')
        return self.c.eval('__crbRequire("LELW")[' + json.dumps(exports[operation]) + ']({...' + json.dumps(args) + ',scope:__crbAccessScope,source:"codex"})')

    def remove_project(self, project_id):
        capture_function(self.c, '__crbRequire("SLfQ").vP', 'R', '__crbNativeRemoveProject')
        script = 'const r=__crbRequire,s=__crbAccessScope,id=ID;let removed,members;\n        await __crbNativeRemoveProject(s,{projectId:id,projectKind:"local",\n          remove:async()=>{const result=await r("SIT2").y().removeLocal(id);\n            if(!result.removedProject)throw Error("项目已不存在");\n            removed=result.removedProject;members=result.previousMemberships;return result;},\n          restore:async()=>{await r("SIT2").y().upsertLocal({name:removed.name,projectId:id,\n            sources:removed.rootPaths,chatGptBacking:removed.chatGptBacking,\n            chatGptBackingCreation:removed.chatGptBackingCreation},"restore");\n            await r("GaA7").appServices.threadProjectAssignments.restoreMemberships(members);}});\n        return {removed:true,filesPreserved:true};'
        return self.c.eval('(async()=>{' + script.replace('ID', json.dumps(project_id)) + '})()')

    def move_project(self, tid, project_id):
        script = 'const r=__crbRequire,s=__crbAccessScope,id=TID,pid=PID,key=r("d6Ff").z3(id);\n        await __crbManager.hydrateBackgroundThreads([id],{includeTurns:false});\n        const account=s.get(r("SPnB").chatGptAuthenticatedAccountId$),check=()=>{if(s.get(r("SPnB").chatGptAuthenticatedAccountId$)!==account)throw Error("账号已改变");};\n        const [item]=r("N42N").xn(s.get,[key]),task=s.get(r("r6TF").hQ,key);\n        if(!item||item.task.kind!=="local"||task?.kind!=="local"||item.task.summary?.hostId!=="local")throw Error("原 App 尚未读到本机对话");\n        const groups=s.get(r(globalThis.__crbNativeHelperABI===3?"tCrR":"s6B0").VU).groups,source=groups.find(g=>g.threadKeys.includes(key));\n        if(pid&&!groups.some(g=>g.projectId===pid))throw Error("目标项目已变化");\n        const custom=s.get(r("jFzS").QV).find(g=>g.itemKeys.includes(r("FHI1").h8(key)));\n        let from=source?"project:"+source.projectId:"chats";\n        if(custom)from="custom:"+custom.id;if(item.isPinned)from="pinned";\n        if(!source&&!custom&&!item.isPinned&&task.workspaceKind!=="projectless")throw Error("无法确认原项目归属");\n        const placement={threadId:id,sourceContainerId:from,targetContainerId:pid?"project:"+pid:"chats",beforeThreadId:null,useDefaultOrder:true};\n        let failed=false;const context={allProjectGroups:groups,allSidebarItems:[item],\n          worktreesSegment:s.get(r("ndjw").lE,undefined).data?.worktreesSegment,onPlacementError:()=>{failed=true}};\n        const confirmation=r("ZgUq").oI(s,placement,context);\n        if(confirmation)throw Error("原 App 要求额外确认："+JSON.stringify(confirmation));\n        check();const applied=await r("ZgUq").a(s,placement,context);check();\n        if(!applied||failed)throw Error("原 App 未确认项目移动，请刷新核对");return {threadId:id,projectId:pid};'
        return self.c.eval('(async()=>{' + script.replace('TID', json.dumps(tid)).replace('PID', json.dumps(project_id)) + '})()')

    def automation(self, args):
        mode = args['mode']
        if mode not in ('create', 'update', 'delete'):
            raise ValueError('任务操作无效')
        values = {k: v for k, v in args.items() if k not in ('mode', 'destination')}
        if mode != 'delete':
            values.update(modelAuthoredPrompt=True, model=None, reasoningEffort=None)
        script = 'const r=__crbRequire,s=__crbAccessScope,account=s.get(r("SPnB").chatGptAuthenticatedAccountId$);\n        const result=await r("d9i7").t[MODE](ARGS);\n        if(s.get(r("SPnB").chatGptAuthenticatedAccountId$)!==account)throw Error("账号已变化，请核对任务");\n        if(result?.success===false)throw Error("原 App 未确认任务修改："+(result.status??"unknown"));\n        await s.queryClient.invalidateQueries({queryKey:r("NVPY").YL});return result;'
        return self.c.eval('(async()=>{' + script.replace('MODE', json.dumps(mode)).replace('ARGS', json.dumps(values)) + '})()')

    def share(self, tid, command_id):
        script = 'const r=__crbRequire,s=__crbAccessScope;\n        if(!s.get(r("OMIV").JW,"4157559322"))throw Error("当前账号未开放分享对话");\n        await Promise.all([222773,925681,709166,512663,143320,670819].map(id=>r.e(id)));\n        const result=await r("TaKu").publishSharedSnapshot(s,{conversationId:TID,hostId:"local",callId:CID},new AbortController().signal);\n        return {url:result.shareUrl,shareId:result.shareId};'
        return self.c.eval('(async()=>{' + script.replace('TID', json.dumps(tid)).replace('CID', json.dumps(command_id)) + '})()')

    def open_review(self, tid, target):
        navigation = self.c.eval((Path(__file__).parent / 'native_nav_probe.js').read_text(encoding='utf-8'))
        if not navigation.get('found'):
            raise ValueError('原 App 导航接口尚未就绪')
        script = 'const r=__crbRequire,s=__crbAccessScope,target=TARGET;\n        const panel=r("EpL9").Br(r("iwl5").BB("review"));\n        if(!panel||panel.isAvailableInApp?.(s)===false)throw Error("原 App 未提供审阅页");\n        const request={action:{type:"windows.tabs.open",windowId:"current",target,threadId:TID},\n          sourceHostId:"local",sourceThreadId:TID,targetThreadId:TID};\n        if(r("CSxw").$t())await r("x8kQ").w(request);else r("Mzpz").Wb(s,request);\n        await __crbNavigateThread(TID,"local");\n        return {status:"queued",threadId:TID};'
        return self.c.eval('(async()=>{' + script.replace('TID', json.dumps(tid)).replace('TARGET', json.dumps(target)) + '})()')

    def enqueue(self, tid, message):
        script = 'const message=MESSAGE, s=__crbAccessScope, r=__crbRequire;\n        return r("seW7").h({scope:s,managerHostId:"local",hostId:"local",\n          targetConversationId:TID,cwd:message.cwd,context:message.context,restoreMessage:message,\n          clientUserMessageId:message.id,agentMode:"auto",permissionProfileId:null,\n          shouldSendPermissionOverrides:false,usePermissionSelection:s.get(r("OMIV").JW,"4226282475")===true,\n          turnTrigger:"composer_queue"},{queueModeOverride:"queue"});'
        return self.c.eval('(async()=>{' + script.replace('MESSAGE', json.dumps(message)).replace('TID', json.dumps(tid)) + '})()')

    def queue_action(self, operation, tid, args):
        if operation not in ('resume', 'reorder', 'send_now', 'edit', 'delete'):
            raise ValueError('Unknown queue action')
        script = 'const m=__crbManager,q=await m.getTurnCoordinator();\ntry { BODY } finally { q[Symbol.dispose]?.(); }'
        if operation == 'resume':
            body = 'const rows=__crbAccessScope.get(__crbRequire("MYVk").Ax,{hostId:"local",threadId:TID})??[];\n                const paused=rows.some(row=>row.pausedReason==="Interrupted before the steer was accepted.");\n                if(paused)await q.resumeInterruptedQueuedMessages(TID);return {resumed:paused};'
        elif operation in ('edit', 'delete'):
            body = 'const hold=await q.deferAutomaticTurns(TID);\n                try {\n                  const removed=await q.removeQueuedMessage(TID,ARGS.messageId);\n                  if(!removed)throw Error("队列消息已变化");\n                  if(OP==="delete")return {deleted:true};\n                  if(removed.canRestore===false)throw Error("原 App 已接管此消息，不能恢复编辑");\n                  // The admitted serverSubmission contains already-serialized OLD input.\n                  // Reprepare through the native context/attachment path after editing.\n                  const edited={...removed,serverSubmission:undefined,message:{...removed.message,text:ARGS.text,\n                    editableMarkdown:ARGS.text,context:{...removed.message.context,prompt:ARGS.text}}};\n                  try {const id=await q.restoreQueuedMessage(TID,edited);return {edited:true,messageId:id};}\n                  catch(error){await q.restoreQueuedMessage(TID,removed);throw error;}\n                } finally {hold[Symbol.dispose]?.();}'.replace('OP', json.dumps(operation))
        elif operation == 'reorder':
            body = 'await q.reorderQueuedMessages(TID,ARGS.messageIds);return {reordered:true};'
        else:
            body = 'const result=await q.sendQueuedMessageNow(TID,ARGS.messageId,{},\n                __crbRequire("UaU4")._(__crbAccessScope,"local","queued"));\n                if(!result)throw Error("原 App 尚未接受立即发送");return result;'
        return self.c.eval('(async()=>{' + script.replace('BODY', body).replace('TID', json.dumps(tid)).replace('ARGS', json.dumps(args)) + '})()')

    def fork(self, tid, environment, last_turn=None):
        if environment not in ('same-directory', 'worktree'):
            raise ValueError('分支位置无效')
        state = self.bridge.state(tid)
        cwd = state.get('cwd')
        if not cwd or not Path(cwd).is_absolute():
            raise ValueError('分支源工作目录无效')
        if last_turn and last_turn not in {t['id'] for t in self.bridge.history(tid)}:
            raise ValueError('分支起点已变化')
        args = {'sourceConversationId': tid, 'sourceWorkspaceRoot': cwd}
        if environment == 'same-directory':
            args = {'sourceConversationId': tid, 'cwd': cwd, 'workspaceRoots': [cwd]}
            if last_turn:
                args['targetTurnId'] = last_turn
            if self.c.state.get('fixtureProvider'):
                args['config'] = {'model_provider': self.c.state['fixtureProvider']}
            result = self.c.eval('__crbRequire("IhcX").y(__crbAccessScope,"local",' + json.dumps(args) + ')')
            if not result or not result.get('conversationId'):
                raise RuntimeError('原 App 未确认分支，请刷新核对')
            return {'threadId': result['conversationId'], 'sourceThreadId': tid, 'pending': False, 'synchronization': result.get('synchronization')}
        self.c.eval('__crbRequire("iQgv").V("git").request({method:"invalidate-stable-metadata",params:{cwd:' + json.dumps(cwd) + ',hostConfig:__crbAccessScope.get(__crbRequire("ndjw").fm,"local"),operationSource:"fork_conversation_actions"}})')
        if last_turn:
            capture_function(self.c, '__crbRequire("YfKQ").TD', 'O', '__crbForkCollaborationMode')
            script = (Path(__file__).parent / 'native_worktree.js').read_text(encoding='utf-8')
            for placeholder, value in [('SOURCE_THREAD_ID', tid), ('SOURCE_WORKSPACE_ROOT', cwd), ('TARGET_TURN_ID', last_turn)]:
                script = script.replace(placeholder, json.dumps(value))
            result = self.c.eval(script)
        else:
            args['localEnvironmentSelectionsByWorkspace'] = {}
            result = self.c.eval('__crbRequire("YfKQ").TD(__crbAccessScope,' + json.dumps(args) + ')')
        if not result or not result.get('clientThreadId'):
            raise RuntimeError('原 App 未创建工作区；请检查 Git 仓库状态')
        navigation = self.c.eval((Path(__file__).parent / 'native_nav_probe.js').read_text(encoding='utf-8'))
        if not navigation.get('found'):
            return {**result, 'sourceThreadId': tid, 'pending': True, 'warning': '工作区已登记，等待原 App 打开并完成创建'}
        self.c.eval('__crbNavigateThread(' + json.dumps(result['clientThreadId']) + ',"local");true')
        return {**result, 'sourceThreadId': tid, 'pending': True}

    def fork_status(self, client_id):
        if not isinstance(client_id, str) or not client_id.startswith('client-new-thread:'):
            raise ValueError('分支确认标识无效')
        actual = self.c.eval('__crbAccessScope.get(__crbRequire("V3rO").Tl,' + json.dumps(client_id) + ')')
        return {'threadId': actual, 'clientThreadId': client_id, 'pending': not bool(actual)}

    def preferences(self, args):
        script = 'const r=__crbRequire,s=__crbAccessScope,a=r("IhEn").xy.parse(ARGS),\n            account=s.get(r("SPnB").chatGptAuthenticatedAccountId$);\n        if(s.get(r(globalThis.__crbNativeHelperABI===3?"OFP1":"eFn4").VJ).status!=="allowed")throw Error("当前账号没有提供 Codex 侧栏设置");\n        if(a.grouping?.surface&&a.grouping.surface!=="codex")throw Error("仅支持 Codex 侧栏");\n        if(a.grouping?.mode==="connection"&&!r("TkZM").FQ(s.get,{mode:s.get(r("DZgh").dW,"codex"),sidebarMode:"codex"}))\n            throw Error("当前没有可分组的远程连接");\n        if(a.grouping?.mode==="folder"&&!s.get(r("OM3m").Op))throw Error("原 App 未提供文件夹分组");\n        if(a.sorting?.chats&&a.sorting?.projects&&a.sorting.chats!==a.sorting.projects)\n            throw Error("项目和普通对话共用排序设置");\n        const sorting=a.sorting?.chats??a.sorting?.projects;\n        if(sorting){if(!s.get(r("pSzu").by).initialized)r("DZgh").FH(s);r("v8tC").R2(s,"codex",sorting);}\n        if(a.sorting?.pinned)r("EDyN").qO(s,a.sorting.pinned);\n        if(a.grouping)r("DZgh").Q3(s,"codex",a.grouping.mode);\n        if(s.get(r("SPnB").chatGptAuthenticatedAccountId$)!==account)throw Error("账号已改变，请刷新");\n        return __crbNative_e8(s,"codex");'
        return self.c.eval('(()=>{' + script.replace('ARGS', json.dumps(args)) + '})()')

    def reorder_projects(self, ids):
        raw = self.sidebar()
        keys = next((s['itemKeys'] for s in raw.get('sections', []) if s['sectionId'] in ('threads', 'projects')), [])
        visible = [key[14:] for key in keys if key.startswith('codex:project:')]
        if len(ids) != len(set(ids)) or set(ids) != set(visible):
            raise ValueError('默认分区项目已变化，请刷新')
        script = 'const r=__crbRequire,s=__crbAccessScope,ids=IDS,visible=VISIBLE,account=s.get(r("SPnB").chatGptAuthenticatedAccountId$);\n        const check=()=>{if(!s.get(r("SPnB").chatGptAuthenticatedAccountId$)||s.get(r("SPnB").chatGptAuthenticatedAccountId$)!==account)throw Error("账号已改变");};check();\n        const old=await r("GaA7").appServices.projectPresentation.readOrder()??[];check();\n        const all=[...new Set([...old,...visible])],owned=new Set(visible);let next=0;\n        const order=all.map(id=>owned.has(id)?ids[next++]:id);\n        await r("aDVs").U(s,order);check();\n        const before=s.get(r("Og9d").YT),wanted=ids.map(id=>"codex:project:"+id);\n        const combined=r("y5af").fp({threadIds:[...new Set([...before,...KEYS])],visibleThreadIds:visible.map(id=>"codex:project:"+id),nextVisibleThreadIds:wanted});\n        r("Og9d").cU(s,combined);return {projectIds:ids};'
        return self.c.eval('(async()=>{' + script.replace('IDS', json.dumps(ids)).replace('VISIBLE', json.dumps(visible)).replace('KEYS', json.dumps(keys)) + '})()')

    def reorder_section_keys(self, sid, before, after):
        if len(before) != len(after) or len(set(after)) != len(after) or set(before) != set(after):
            raise ValueError('分区成员已变化')
        script = 'const r=__crbRequire,s=__crbAccessScope,id=SID,before=BEFORE,after=AFTER,account=s.get(r("SPnB").chatGptAuthenticatedAccountId$);\n        const check=()=>{if(!s.get(r("SPnB").chatGptAuthenticatedAccountId$)||s.get(r("SPnB").chatGptAuthenticatedAccountId$)!==account)throw Error("账号已改变");};check();\n        if(JSON.stringify(__crbNative_t8(s,id).itemKeys)!==JSON.stringify(before))throw Error("分区成员或顺序已变化");\n        await r("jFzS").Rp(s,id,after,null,{verifyServerOrder:true});check();\n        if(JSON.stringify(__crbNative_t8(s,id).itemKeys)!==JSON.stringify(after))throw Error("原 App 未确认分区顺序");\n        return {sectionId:id};'
        return self.c.eval('(async()=>{' + script.replace('SID', json.dumps(sid)).replace('BEFORE', json.dumps(before)).replace('AFTER', json.dumps(after)) + '})()')

    def reorder_threads(self, sid, ids):
        raw = self.sidebar()
        before = next((s['itemKeys'] for s in raw.get('sections', []) if s['sectionId'] == sid), None)
        if before is None:
            raise ValueError('分区不存在')
        local = [k for k in before if k.startswith('codex:thread:local:')]
        if len(ids) != len(set(ids)) or set(ids) != {k[19:] for k in local}:
            raise ValueError('分区中的对话已变化')
        iterator = iter(('codex:thread:local:' + tid for tid in ids))
        after = [next(iterator) if k in local else k for k in before]
        if sid != 'pinned':
            return self.reorder_section_keys(sid, before, after)
        script = 'const r=__crbRequire,s=__crbAccessScope,ids=IDS;\n        const account=s.get(r("SPnB").chatGptAuthenticatedAccountId$),check=()=>{if(!s.get(r("SPnB").chatGptAuthenticatedAccountId$)||s.get(r("SPnB").chatGptAuthenticatedAccountId$)!==account)throw Error("账号已改变");};check();\n        const q=s.query.snapshot(r("ay73").yQ);let old=(q.getData()??await q.fetch()).threadIds;check();\n        if(!ids.every(id=>old.includes(id)))throw Error("置顶集合已变化");\n        const visible=new Set(ids);let position=0;const desired=old.map(id=>visible.has(id)?ids[position++]:id);\n        if(s.get(r("ay73").XF)){\n          if(q.getData()?.serverOrderedThreadIds==null)throw Error("原 App 尚未准备置顶排序");\n          for(let i=0;i<desired.length;i++){if(old[i]===desired[i])continue;const next=old.filter(x=>x!==desired[i]);next.splice(i,0,desired[i]);await r("Szqd").BE(s,{pinnedThreadIds:old,nextPinnedThreadIds:next});check();old=next;}\n        }else{await r("UXmr").x(desired);check();q.setData({threadIds:desired});}\n        r("EDyN").qO(s,"manual");r("Og9d").PT(s,"all",AFTER,BEFORE);return {sectionId:"pinned",threadIds:ids};'
        return self.c.eval('(async()=>{' + script.replace('IDS', json.dumps(ids)).replace('AFTER', json.dumps(after)).replace('BEFORE', json.dumps(before)) + '})()')

    def sections_enabled(self):
        return self.c.eval('__crbAccessScope.get(__crbRequire(globalThis.__crbNativeHelperABI===3?"OFP1":"eFn4").VJ).status==="allowed"') is True

    def new_thread(self, payload, command_id):
        prompt = payload.get('prompt')
        if not isinstance(prompt, str) or not 0 < len(prompt.strip()) <= 32000:
            raise ValueError('首条消息需为 1–32000 字符')
        models = {row['id']: row for row in self.bridge.models()}
        model = payload.get('model') or next((m['id'] for m in models.values() if m.get('isDefault')), None)
        if model not in models:
            raise ValueError('原 App 当前没有所选模型')
        effort = payload.get('effort') or models[model].get('defaultEffort')
        if effort and effort not in {row['id'] for row in models[model]['efforts']}:
            raise ValueError('所选模型不支持该推理档位')
        tier = payload.get('serviceTier', 'default')
        if tier not in {row['id'] for row in models[model]['serviceTiers']}:
            raise ValueError('所选模型不支持该速度档位')
        if 'fullAccess' in payload and type(payload['fullAccess']) is not bool:
            raise ValueError('权限开关无效')
        project_id = payload.get('projectId')
        project = next((row for row in self.bridge.catalog()[1] if row['id'] == project_id), None)
        if project_id and project is None:
            raise ValueError('项目登记已变化')
        target = {'type': 'project', 'projectId': project['desktopId'], 'environment': {'type': 'local'}} if project else {'type': 'projectless'}
        args = {'target': target, 'model': model, 'thinking': effort, 'prompt': '', 'title': 'CRB 新对话', 'startWithoutFirstTurn': {'title': 'CRB 新对话'}, 'threadSource': 'user', 'turnTrigger': 'user'}
        if self.bridge.c.state.get('fixtureProvider'):
            args['config'] = {'model_provider': self.bridge.c.state['fixtureProvider']}
        result = self.c.eval('__crbRequire("eYlV").Nw({...' + json.dumps(args) + ',scope:__crbAccessScope})')
        created = result.get('result') or {}
        if created.get('status') != 'created' or not created.get('conversationId'):
            return {'unknown': True, 'creation': result, 'warning': '原 App 未确认新对话，请刷新后核对'}
        tid = created['conversationId']
        try:
            self.bridge.call('updateThreadSettingsForNextTurn', tid, {'model': model, 'effort': effort, 'serviceTier': tier})
            if 'fullAccess' in payload:
                self.bridge.permissions(tid, {'fullAccess': payload['fullAccess']})
            sent = self.bridge.send_native(tid, prompt, command_id)
        except Exception as exc:
            return {'ok': False, 'threadId': tid, 'error': '已创建空对话，首条发送未确认：' + str(exc), 'unknown': True}
        self.bridge.watch[tid] = __import__('time').monotonic() + 10
        return {'threadId': tid, **sent}

    def section_action(self, operation, args):
        if not self.sections_enabled():
            raise ValueError('当前登录状态未提供原 App 分区功能')
        schema = {'create': 'NQ', 'rename': 'tp', 'delete': 'gP', 'move_thread': 'lJ', 'move_project': 'MH', 'reorder_sections': 've'}
        if operation not in schema:
            raise ValueError('Unknown section action')
        script = 'const r=__crbRequire,s=__crbAccessScope,m=r("jFzS");\nconst a=r("GQGg")[SCHEMA].parse(ARGS), account=s.get(r("SPnB").chatGptAuthenticatedAccountId$);\nconst check=()=>{if(!s.get(r("SPnB").chatGptAuthenticatedAccountId$)||s.get(r("SPnB").chatGptAuthenticatedAccountId$)!==account)\n throw Error("账号或分区状态已改变，请刷新");};check();'
        script = script.replace('SCHEMA', json.dumps(schema[operation])).replace('ARGS', json.dumps(args))
        if operation == 'create':
            script += 'const id=m.Jn(s,a.name);if(!id)throw Error("原 App 未创建分区");check();return r("BPcc").pJ(__crbNative_t8(s,id));'
        elif operation in ('rename', 'delete'):
            script += '__crbNative_t8(s,a.sectionId);m.' + ('qF(s,a.sectionId,a.name)' if operation == 'rename' else 'HW(s,a.sectionId)') + ';check();return {sectionId:a.sectionId};'
        elif operation in ('move_thread', 'move_project'):
            script += 'const result=await __crbNative_t4(s,a);check();return result;'
        else:
            script += 'const known=new Map(s.get(m.iH).map(id=>[id.startsWith("custom:")?id.slice(7):id,id]));\nconst ids=a.sectionIds.map(id=>known.get(id==="projects"?"threads":id));\nif(ids.some(id=>!id)||new Set(ids).size!==ids.length||!s.get(m.QV).every(row=>a.sectionIds.includes(row.id)))\n throw Error("分区列表已变化");m.ZT(s,ids);check();return {sections:s.get(m.QV).map(r("BPcc").pJ)};'
        return self.c.eval('(async()=>{' + script + '})()')
