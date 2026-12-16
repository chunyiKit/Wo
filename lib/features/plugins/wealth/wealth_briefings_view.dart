import 'package:flutter/material.dart';

import '../../../data/models.dart';
import '../../../data/wo_session.dart';
import '../../../theme/wo_tokens.dart';
import '../../../widgets/async_view.dart';
import '../../../widgets/member_avatar.dart';
import '../../../widgets/wo_card.dart';
import 'wealth_common.dart';

class _BriefingsBundle {
  const _BriefingsBundle({
    required this.briefings,
    required this.decisions,
  });

  final List<WealthBriefing> briefings;
  final List<WealthDecision> decisions;
}

/// 「研报日志」Tab：上半部分切换「AI 研报」与「投资决策日志」，
/// 支持查看由 Mac 端 Antigravity（Gemini 4 Neon）推送的宏观简报、
/// 手机端家庭 AI 备用生成，以及按研报一键记录家庭投资决策。
class WealthBriefingsView extends StatefulWidget {
  const WealthBriefingsView({
    super.key,
    required this.refreshSignal,
    required this.onChanged,
  });

  final Listenable refreshSignal;
  final VoidCallback onChanged;

  @override
  State<WealthBriefingsView> createState() => _WealthBriefingsViewState();
}

class _WealthBriefingsViewState extends State<WealthBriefingsView> {
  late Future<_BriefingsBundle> _future;
  _BriefingsBundle? _data;
  bool _loaded = false;
  bool _showDecisions = false;
  bool _generating = false;

  @override
  void initState() {
    super.initState();
    widget.refreshSignal.addListener(_refreshSilently);
  }

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    if (!_loaded) {
      _loaded = true;
      _future = _fetch()..then(_store);
    }
  }

  @override
  void dispose() {
    widget.refreshSignal.removeListener(_refreshSilently);
    super.dispose();
  }

  Future<_BriefingsBundle> _fetch() async {
    final session = WoScope.of(context);
    final fid = session.currentFamilyId;
    if (fid == null) {
      return const _BriefingsBundle(briefings: [], decisions: []);
    }
    final res = await Future.wait([
      session.api.wealthBriefings(fid),
      session.api.wealthDecisions(fid),
    ]);
    return _BriefingsBundle(
      briefings: res[0] as List<WealthBriefing>,
      decisions: res[1] as List<WealthDecision>,
    );
  }

  void _store(_BriefingsBundle b) {
    if (mounted) setState(() => _data = b);
  }

  Future<void> _retry() {
    setState(() {
      _data = null;
      _future = _fetch()..then(_store);
    });
    return _future;
  }

  Future<void> _refreshSilently() async {
    try {
      final b = await _fetch();
      if (mounted) setState(() => _data = b);
    } catch (_) {
      // 拉取失败保留旧数据。
    }
  }

  Future<void> _generateWithFamilyAi() async {
    if (_generating) return;
    final session = WoScope.of(context);
    final fid = session.currentFamilyId;
    if (fid == null) return;
    setState(() => _generating = true);
    try {
      await session.api.generateWealthBriefing(fid);
      if (mounted) {
        setState(() => _generating = false);
        await _refreshSilently();
        widget.onChanged();
        showWealthToast(context, '已用家庭 AI 生成即时简报');
      }
    } catch (e) {
      if (mounted) {
        setState(() => _generating = false);
        showWealthToast(context, wealthErrorMessage(e));
      }
    }
  }

  Future<void> _recordDecision({
    String? briefingId,
    String? defaultTarget,
    String? defaultRationale,
    String? defaultSignal,
  }) async {
    final targetCtrl = TextEditingController(text: defaultTarget ?? '');
    final amountCtrl = TextEditingController();
    final rationaleCtrl = TextEditingController(text: defaultRationale ?? '');
    var actionType = 'dca';

    final confirmed = await showWoDialog<bool>(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setLocal) => WoAlertDialog(
          title: const Text('记录投资决策'),
          content: SingleChildScrollView(
            child: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                Wrap(
                  spacing: 6,
                  runSpacing: 4,
                  children: [
                    for (final a in decisionActionOptions)
                      WoChoiceChip(
                        label: Text(decisionActionLabel(a)),
                        selected: actionType == a,
                        onSelected: (_) => setLocal(() => actionType = a),
                      ),
                  ],
                ),
                const SizedBox(height: 10),
                WoTextField(
                  controller: targetCtrl,
                  decoration: const InputDecoration(
                    labelText: '操作标的',
                    hintText: '如 沪深300ETF (510300)',
                  ),
                ),
                const SizedBox(height: 8),
                WoTextField(
                  controller: amountCtrl,
                  keyboardType:
                      const TextInputType.numberWithOptions(decimal: true),
                  decoration: const InputDecoration(
                    labelText: '操作金额',
                    prefixText: '¥ ',
                  ),
                ),
                const SizedBox(height: 8),
                WoTextField(
                  controller: rationaleCtrl,
                  maxLines: 3,
                  decoration: const InputDecoration(
                    labelText: '决策理由（供未来复盘）',
                    hintText: '记录当时估值分位、宏观背景与纪律依据',
                  ),
                ),
              ],
            ),
          ),
          actions: [
            WoTextButton(
              onPressed: () => Navigator.of(ctx).pop(false),
              child: const Text('取消'),
            ),
            WoFilledButton(
              onPressed: () => Navigator.of(ctx).pop(true),
              child: const Text('保存记录'),
            ),
          ],
        ),
      ),
    );
    final target = targetCtrl.text.trim();
    final amount = double.tryParse(amountCtrl.text.trim()) ?? 0;
    final rationale = rationaleCtrl.text.trim();
    targetCtrl.dispose();
    amountCtrl.dispose();
    rationaleCtrl.dispose();

    if (confirmed != true || target.isEmpty || rationale.isEmpty || !mounted) {
      return;
    }
    final session = WoScope.of(context);
    final fid = session.currentFamilyId;
    if (fid == null) return;
    try {
      await session.api.createWealthDecision(
        fid,
        briefingId: briefingId,
        actionType: actionType,
        targetName: target,
        amount: amount,
        rationale: rationale,
        snapshotSignal: defaultSignal,
      );
      await _refreshSilently();
      widget.onChanged();
      if (mounted) showWealthToast(context, '已写入家庭决策日志');
    } catch (e) {
      if (mounted) showWealthToast(context, wealthErrorMessage(e));
    }
  }

  Future<void> _openBriefingDetail(WealthBriefing b) async {
    await Navigator.of(context).push(
      MaterialPageRoute(
        builder: (_) => _BriefingDetailPage(
          briefing: b,
          onLogAction: (action) => _recordDecision(
            briefingId: b.id,
            defaultTarget: '${action.action}（${action.bucket}）',
            defaultRationale: action.reason,
            defaultSignal: b.marketTemperature,
          ),
        ),
      ),
    );
    await _refreshSilently();
  }

  Future<void> _deleteDecision(WealthDecision d) async {
    final confirmed = await showWoDialog<bool>(
      context: context,
      builder: (ctx) => WoAlertDialog(
        title: const Text('删除决策记录'),
        content: Text('确定删除「${d.targetName}」这条决策日志吗？'),
        actions: [
          WoTextButton(
            onPressed: () => Navigator.of(ctx).pop(false),
            child: const Text('取消'),
          ),
          WoTextButton(
            onPressed: () => Navigator.of(ctx).pop(true),
            child: const Text('删除'),
          ),
        ],
      ),
    );
    if (confirmed != true || !mounted) return;
    final session = WoScope.of(context);
    final fid = session.currentFamilyId;
    if (fid == null) return;
    try {
      await session.api.deleteWealthDecision(fid, d.id);
      await _refreshSilently();
    } catch (e) {
      if (mounted) showWealthToast(context, wealthErrorMessage(e));
    }
  }

  @override
  Widget build(BuildContext context) {
    final cached = _data;
    return cached != null
        ? _content(context, cached)
        : AsyncView<_BriefingsBundle>(
            future: _future,
            onRetry: _retry,
            builder: _content,
          );
  }

  Widget _content(BuildContext context, _BriefingsBundle bundle) {
    final wo = context.wo;
    final t = Theme.of(context).textTheme;
    return RefreshIndicator(
      onRefresh: _refreshSilently,
      child: ListView(
        padding: const EdgeInsets.fromLTRB(
          WoTokens.space4,
          WoTokens.space4,
          WoTokens.space4,
          100,
        ),
        children: [
          Row(
            children: [
              WoChoiceChip(
                label: Text('AI 研报 (${bundle.briefings.length})'),
                selected: !_showDecisions,
                onSelected: (_) => setState(() => _showDecisions = false),
              ),
              const SizedBox(width: 8),
              WoChoiceChip(
                label: Text('决策日志 (${bundle.decisions.length})'),
                selected: _showDecisions,
                onSelected: (_) => setState(() => _showDecisions = true),
              ),
              const Spacer(),
              if (!_showDecisions)
                WoOutlinedButton(
                  onPressed: _generating ? null : _generateWithFamilyAi,
                  child: _generating
                      ? const SizedBox(
                          width: 14,
                          height: 14,
                          child: WoProgressIndicator(strokeWidth: 2),
                        )
                      : const Text('即时复盘'),
                )
              else
                WoFilledButton(
                  onPressed: () => _recordDecision(),
                  child: const Text('记决策'),
                ),
            ],
          ),
          const SizedBox(height: WoTokens.space3),
          if (!_showDecisions) ...[
            if (bundle.briefings.isEmpty)
              WoCard(
                child: Column(
                  children: [
                    const Text('📰', style: TextStyle(fontSize: 32)),
                    const SizedBox(height: 8),
                    Text('暂无 AI 宏观研报', style: t.titleSmall),
                    const SizedBox(height: 4),
                    Text(
                      '在 Mac 端用 Antigravity（Gemini 4 Neon）跑一次理财同步即可推送到这里；也可点右上角「即时复盘」使用家庭已配置文本 AI。',
                      textAlign: TextAlign.center,
                      style: t.bodySmall?.copyWith(color: wo.fgMid),
                    ),
                  ],
                ),
              )
            else
              for (final b in bundle.briefings) ...[
                WoCard(
                  onTap: () => _openBriefingDetail(b),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Row(
                        children: [
                          Text(
                            b.periodLabel,
                            style: t.labelSmall?.copyWith(
                              color: wo.accent,
                              fontWeight: FontWeight.w700,
                            ),
                          ),
                          const Spacer(),
                          signalBadge(context, b.marketTemperature,
                              compact: true),
                        ],
                      ),
                      const SizedBox(height: 6),
                      Text(
                        b.title,
                        style: t.titleSmall?.copyWith(
                          fontWeight: FontWeight.w700,
                        ),
                      ),
                      const SizedBox(height: 4),
                      Text(
                        b.summary,
                        maxLines: 3,
                        overflow: TextOverflow.ellipsis,
                        style: t.bodySmall?.copyWith(color: wo.fgMid),
                      ),
                      const SizedBox(height: 8),
                      Row(
                        children: [
                          Text(
                            '${b.modelName} · ${b.newsHighlights.length}条新闻 · ${b.actionItems.length}项建议',
                            style: t.labelSmall?.copyWith(color: wo.fgDim),
                          ),
                          const Spacer(),
                          Text(
                            formatDateTimeShort(b.createdAt),
                            style: t.labelSmall?.copyWith(color: wo.fgDim),
                          ),
                        ],
                      ),
                    ],
                  ),
                ),
                const SizedBox(height: WoTokens.space2),
              ],
          ] else ...[
            if (bundle.decisions.isEmpty)
              WoCard(
                child: Column(
                  children: [
                    const Text('📝', style: TextStyle(fontSize: 32)),
                    const SizedBox(height: 8),
                    Text('还没有决策日志', style: t.titleSmall),
                    const SizedBox(height: 4),
                    Text(
                      '每次买入、定投、止盈或旧仓置换时记下当时的估值和理由，半年后复盘会非常有价值。',
                      textAlign: TextAlign.center,
                      style: t.bodySmall?.copyWith(color: wo.fgMid),
                    ),
                  ],
                ),
              )
            else
              for (final d in bundle.decisions) ...[
                WoCard(
                  onLongPress: () => _deleteDecision(d),
                  padding: const EdgeInsets.all(WoTokens.space3),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Row(
                        children: [
                          Container(
                            padding: const EdgeInsets.symmetric(
                              horizontal: 7,
                              vertical: 2,
                            ),
                            decoration: BoxDecoration(
                              color: wo.accentSoft,
                              borderRadius: BorderRadius.circular(6),
                            ),
                            child: Text(
                              decisionActionLabel(d.actionType),
                              style: TextStyle(
                                fontSize: 11,
                                color: wo.accentDeep,
                                fontWeight: FontWeight.w600,
                              ),
                            ),
                          ),
                          const SizedBox(width: 8),
                          Expanded(
                            child: Text(
                              d.targetName,
                              style: t.bodyMedium?.copyWith(
                                fontWeight: FontWeight.w600,
                              ),
                            ),
                          ),
                          if (d.amount > 0)
                            Text(
                              formatYuan(d.amount),
                              style: t.titleSmall?.copyWith(
                                fontWeight: FontWeight.w700,
                              ),
                            ),
                        ],
                      ),
                      const SizedBox(height: 6),
                      Text(
                        d.rationale,
                        style: t.bodySmall?.copyWith(color: wo.fgMid),
                      ),
                      const SizedBox(height: 8),
                      Row(
                        children: [
                          MemberAvatar(
                            url: d.creatorAvatarUrl,
                            emoji: d.creatorEmoji ?? '👤',
                            size: 16,
                          ),
                          const SizedBox(width: 6),
                          Text(
                            '${d.creatorName ?? '家庭成员'} · ${formatDateTimeShort(d.executedAt)}',
                            style: t.labelSmall?.copyWith(color: wo.fgDim),
                          ),
                          const Spacer(),
                          if (d.snapshotSignal != null)
                            signalBadge(context, d.snapshotSignal!,
                                compact: true),
                        ],
                      ),
                    ],
                  ),
                ),
                const SizedBox(height: WoTokens.space2),
              ],
          ],
        ],
      ),
    );
  }
}

class _BriefingDetailPage extends StatelessWidget {
  const _BriefingDetailPage({
    required this.briefing,
    required this.onLogAction,
  });

  final WealthBriefing briefing;
  final Future<void> Function(WealthBriefingActionItem action) onLogAction;

  @override
  Widget build(BuildContext context) {
    final wo = context.wo;
    final t = Theme.of(context).textTheme;
    return WoScaffold(
      backgroundColor: wo.bg,
      appBar: WoAppBar(title: Text(briefing.periodLabel)),
      body: SafeArea(
        child: ListView(
          padding: const EdgeInsets.all(WoTokens.space4),
          children: [
            WoCard(
              color: wo.wealth,
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Row(
                    children: [
                      signalBadge(context, briefing.marketTemperature),
                      const Spacer(),
                      Text(
                        briefing.modelName,
                        style: t.labelSmall?.copyWith(color: wo.fgMid),
                      ),
                    ],
                  ),
                  const SizedBox(height: 8),
                  Text(
                    briefing.title,
                    style: t.titleMedium?.copyWith(fontWeight: FontWeight.w700),
                  ),
                  const SizedBox(height: 6),
                  Text(briefing.summary, style: t.bodyMedium),
                ],
              ),
            ),
            if (briefing.actionItems.isNotEmpty) ...[
              const SizedBox(height: WoTokens.space3),
              WoCard(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text('本期行动建议', style: t.titleSmall),
                    for (final a in briefing.actionItems) ...[
                      const Divider(height: 18),
                      Row(
                        children: [
                          Expanded(
                            child: Text(
                              '${a.action}${a.amountHint != null ? ' · ${a.amountHint}' : ''}',
                              style: t.bodyMedium?.copyWith(
                                fontWeight: FontWeight.w700,
                              ),
                            ),
                          ),
                          WoTextButton(
                            onPressed: () => onLogAction(a),
                            child: const Text('记决策'),
                          ),
                        ],
                      ),
                      Text(
                        a.reason,
                        style: t.bodySmall?.copyWith(color: wo.fgMid),
                      ),
                    ],
                  ],
                ),
              ),
            ],
            if (briefing.newsHighlights.isNotEmpty) ...[
              const SizedBox(height: WoTokens.space3),
              WoCard(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text('高信噪比宏观与新闻要点', style: t.titleSmall),
                    for (final n in briefing.newsHighlights) ...[
                      const Divider(height: 18),
                      Text(
                        '[${n.category}] ${n.headline}',
                        style: t.bodyMedium?.copyWith(
                          fontWeight: FontWeight.w600,
                        ),
                      ),
                      const SizedBox(height: 2),
                      Text(
                        '影响：${n.impact}',
                        style: t.bodySmall?.copyWith(color: wo.fgMid),
                      ),
                      if (n.source != null && n.source!.isNotEmpty)
                        Text(
                          '来源：${n.source}',
                          style: t.labelSmall?.copyWith(color: wo.fgDim),
                        ),
                    ],
                  ],
                ),
              ),
            ],
            if (briefing.legacyExitNotes != null &&
                briefing.legacyExitNotes!.isNotEmpty) ...[
              const SizedBox(height: WoTokens.space3),
              WoCard(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text('旧仓过渡跟踪', style: t.titleSmall),
                    const SizedBox(height: 6),
                    Text(
                      briefing.legacyExitNotes!,
                      style: t.bodySmall?.copyWith(color: wo.fgMid),
                    ),
                  ],
                ),
              ),
            ],
            if (briefing.riskWarnings.isNotEmpty) ...[
              const SizedBox(height: WoTokens.space3),
              WoCard(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text('风控提醒', style: t.titleSmall),
                    const SizedBox(height: 6),
                    for (final r in briefing.riskWarnings)
                      Padding(
                        padding: const EdgeInsets.only(bottom: 4),
                        child: Text(
                          '• $r',
                          style: t.bodySmall?.copyWith(color: wo.warning),
                        ),
                      ),
                  ],
                ),
              ),
            ],
            if (briefing.rawMarkdown.isNotEmpty &&
                briefing.rawMarkdown != briefing.summary) ...[
              const SizedBox(height: WoTokens.space3),
              WoCard(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text('深度正文', style: t.titleSmall),
                    const SizedBox(height: 8),
                    SelectableText(
                      briefing.rawMarkdown,
                      style: t.bodySmall?.copyWith(height: 1.6),
                    ),
                  ],
                ),
              ),
            ],
            const SizedBox(height: WoTokens.space6),
          ],
        ),
      ),
    );
  }
}
