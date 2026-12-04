// Version-checked native pending-worktree service, including an exact history turn.
(async () => {
  const r = __crbRequire, s = __crbAccessScope;
  const sourceConversationId = SOURCE_THREAD_ID, sourceWorkspaceRoot = SOURCE_WORKSPACE_ROOT;
  const account = s.get(r('SPnB').chatGptAuthenticatedAccountId$);
  const check = () => {
    if (s.get(r('SPnB').chatGptAuthenticatedAccountId$) !== account) throw Error('账号已改变，请核对分支');
  };
  const origins = await r('QCJe').o({dirs: [sourceWorkspaceRoot], hostId: 'local'}, 'fork_conversation_actions');
  if (!(origins.origins.find(row => row.dir === sourceWorkspaceRoot)?.root ?? origins.origins[0]?.root))
    throw Error('新工作树需要 Git 仓库');
  let localEnvironmentConfigPath;
  try {
    const {environments} = await s.query.getOrFetch(r('nn0H').Ly, {hostId: 'local', workspaceRoot: sourceWorkspaceRoot});
    localEnvironmentConfigPath = r('nn0H').rY({canValidateSelection: true, environments, hostId: 'local', selectionsByWorkspace: {}, workspaceRoot: sourceWorkspaceRoot}).resolvedConfigPath;
  } catch {
    localEnvironmentConfigPath = r('nn0H').rY({canValidateSelection: false, environments: [], hostId: 'local', selectionsByWorkspace: {}, workspaceRoot: sourceWorkspaceRoot}).resolvedConfigPath;
  }
  check();
  const label = r('POe9').D(s, sourceConversationId, 'local', await __crbManager.getForkTitleEntries());
  check();
  r('kdqP').Q(s, 'local');
  const localized = s.get(r('svjy').g), messages = r('kB0c').tD;
  const result = r('o27H').tv({scope: s, hostId: 'local',
    label: label ?? localized.formatMessage(messages.forkPendingWorktreeTitle),
    ...(label == null ? {} : {initialThreadTitle: label}),
    sourceWorkspaceRoot, sourceWorkspaceRoots: s.get(r('tl5a').m8, sourceConversationId) ?? [sourceWorkspaceRoot],
    startingState: {type: 'working-tree'}, localEnvironmentConfigPath, launchMode: 'fork-conversation',
    projectAssignment: r('f3xH').k({type: 'assignment', assignment: s.get(r('ndjw').Gm)?.[sourceConversationId], executionHostId: 'local'}),
    prompt: localized.formatMessage(messages.forkPendingWorktreePrompt), startConversationParamsInput: null,
    sourceConversationId, sourceCollaborationMode: __crbForkCollaborationMode(s, sourceConversationId), targetTurnId: TARGET_TURN_ID});
  check();
  r('kfg4').R4(s, {pendingWorktreeId: result.pendingWorktreeId, sourceConversationId, sourceWorkspaceRoot});
  return {clientThreadId: result.clientThreadId};
})()
