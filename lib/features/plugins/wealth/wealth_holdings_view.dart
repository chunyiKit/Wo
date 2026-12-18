import 'package:flutter/material.dart';

import '../../../data/image_pick.dart';
import '../../../data/models.dart';
import '../../../data/wo_session.dart';
import '../../../theme/wo_tokens.dart';
import '../../../widgets/async_view.dart';
import '../../../widgets/member_avatar.dart';
import '../../../widgets/wo_card.dart';
import 'wealth_common.dart';
import 'wealth_holding_edit_page.dart';
import 'wealth_scan_review_page.dart';

class _HoldingsBundle {
  const _HoldingsBundle({
    required this.holdings,
    required this.config,
  });

  final List<WealthHolding> holdings;
  final WealthConfig config;
}

/// 「持仓」Tab：按底层资产穿透合并场内外持仓，独立展示旧仓过渡清理区与独立个股隔离仓，
/// 支持手动记一笔 + 最多 6 张券商/支付宝截图一键批量视觉识别更新。
class WealthHoldingsView extends StatefulWidget {
  const WealthHoldingsView({
    super.key,
    required this.refreshSignal,
    required this.onChanged,
  });

  final Listenable refreshSignal;
  final VoidCallback onChanged;

  @override
  State<WealthHoldingsView> createState() => _WealthHoldingsViewState();
}

class _WealthHoldingsViewState extends State<WealthHoldingsView> {
  late Future<_HoldingsBundle> _future;
  _HoldingsBundle? _data;
  bool _loaded = false;
  bool _scanning = false;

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

  Future<_HoldingsBundle> _fetch() async {
    final session = WoScope.of(context);
    final fid = session.currentFamilyId;
    if (fid == null) {
      return const _HoldingsBundle(
        holdings: [],
        config: WealthConfig(
          emergencyFundTarget: 200000,
          livingExpenseMonths: 6,
          monthlyInvestRatio: 1.0,
          rebalanceDriftPct: 5.0,
          qdiiMaxPremiumPct: 2.5,
          targetAllocations: [],
          valuationThresholds: WealthValuationThresholds(),
        ),
      );
    }
    final results = await Future.wait([
      session.api.wealthHoldings(fid),
      session.api.wealthConfig(fid),
    ]);
    return _HoldingsBundle(
      holdings: results[0] as List<WealthHolding>,
      config: results[1] as WealthConfig,
    );
  }

  void _store(_HoldingsBundle b) {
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
      // 拉取失败保留旧数据，不闪屏。
    }
  }

  Future<void> _notifyAfterMutation() async {
    await _refreshSilently();
    widget.onChanged();
    if (mounted) await WoScope.of(context).refresh();
  }

  Future<void> _openEditor([WealthHolding? existing]) async {
    final config = _data?.config;
    if (config == null) return;
    final changed = await Navigator.of(context).push<bool>(
      MaterialPageRoute(
        builder: (_) => WealthHoldingEditPage(
          config: config,
          existing: existing,
        ),
      ),
    );
    if (changed == true) await _notifyAfterMutation();
  }

  Future<void> _scanScreenshots() async {
    if (_scanning) return;
    final config = _data?.config;
    if (config == null) return;
    final session = WoScope.of(context);
    final fid = session.currentFamilyId;
    if (fid == null) return;

    final images = await pickAndCompressMultiImage(
      maxEdge: 1600,
      quality: 86,
      max: 6,
    );
    if (images.isEmpty || !mounted) return;

    setState(() => _scanning = true);
    try {
      final result = await session.api.scanWealthHoldings(
        fid,
        images: images.map((e) => e.toList()).toList(),
      );
      if (!mounted) return;
      setState(() => _scanning = false);
      if (result.items.isEmpty) {
        showWealthToast(
          context,
          result.warnings.isNotEmpty
              ? result.warnings.join('；')
              : '未识别到有效持仓，请确认截图清晰包含名称与金额',
        );
        return;
      }
      final saved = await Navigator.of(context).push<bool>(
        MaterialPageRoute(
          builder: (_) => WealthScanReviewPage(
            config: config,
            scanResult: result,
          ),
        ),
      );
      if (saved == true) await _notifyAfterMutation();
    } catch (e) {
      if (mounted) {
        setState(() => _scanning = false);
        showWealthToast(context, wealthErrorMessage(e));
      }
    }
  }

  Future<void> _deleteHolding(WealthHolding h) async {
    final confirmed = await showWoDialog<bool>(
      context: context,
      builder: (ctx) => WoAlertDialog(
        title: const Text('删除持仓'),
        content: Text('确定删除「${h.name}」吗？'),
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
      await session.api.deleteWealthHolding(fid, h.id);
      await _notifyAfterMutation();
    } catch (e) {
      if (mounted) showWealthToast(context, wealthErrorMessage(e));
    }
  }

  @override
  Widget build(BuildContext context) {
    final cached = _data;
    return cached != null
        ? _content(context, cached)
        : AsyncView<_HoldingsBundle>(
            future: _future,
            onRetry: _retry,
            builder: _content,
          );
  }

  Widget _content(BuildContext context, _HoldingsBundle bundle) {
    final wo = context.wo;
    final t = Theme.of(context).textTheme;
    final byBucket = <String, List<WealthHolding>>{};
    for (final h in bundle.holdings) {
      byBucket.putIfAbsent(h.bucket, () => []).add(h);
    }

    final bucketOrder = <({String code, String label, String emoji})>[
      for (final b in bundle.config.targetAllocations)
        (code: b.code, label: b.label, emoji: b.emoji),
      (
        code: legacyExitBucket,
        label: specialBucketLabel(legacyExitBucket),
        emoji: specialBucketEmoji(legacyExitBucket),
      ),
      (
        code: satelliteIsolatedBucket,
        label: specialBucketLabel(satelliteIsolatedBucket),
        emoji: specialBucketEmoji(satelliteIsolatedBucket),
      ),
    ];
    final knownCodes = bucketOrder.map((e) => e.code).toSet();
    for (final code in byBucket.keys) {
      if (!knownCodes.contains(code)) {
        bucketOrder.add((code: code, label: code, emoji: '📦'));
      }
    }

    return Stack(
      children: [
        RefreshIndicator(
          onRefresh: _refreshSilently,
          child: ListView(
            padding: const EdgeInsets.fromLTRB(
              WoTokens.space4,
              WoTokens.space4,
              WoTokens.space4,
              110,
            ),
            children: [
              Row(
                children: [
                  Expanded(
                    child: WoFilledButton.icon(
                      onPressed: _scanning ? null : _scanScreenshots,
                      icon: _scanning
                          ? const SizedBox(
                              width: 16,
                              height: 16,
                              child: WoProgressIndicator(strokeWidth: 2),
                            )
                          : const Icon(Icons.document_scanner_outlined, size: 18),
                      label: Text(_scanning ? '正在识别截图…' : '截图批量识别'),
                    ),
                  ),
                  const SizedBox(width: WoTokens.space2),
                  WoOutlinedButton.icon(
                    onPressed: () => _openEditor(),
                    icon: const Icon(Icons.add, size: 18),
                    label: const Text('手动记一笔'),
                  ),
                ],
              ),
              const SizedBox(height: 6),
              Text(
                '支持一次选 1~6 张券商 ETF / 支付宝基金持仓截图，自动去重并匹配已有持仓更新。',
                style: t.labelSmall?.copyWith(color: wo.fgDim),
              ),
              const SizedBox(height: WoTokens.space4),
              if (bundle.holdings.isEmpty)
                WoCard(
                  child: Column(
                    children: [
                      const Text('📊', style: TextStyle(fontSize: 32)),
                      const SizedBox(height: 8),
                      Text('还没有录入持仓', style: t.titleSmall),
                      const SizedBox(height: 4),
                      Text(
                        '点击上方「截图批量识别」把券商和支付宝持仓图一次性导进来，或点「手动记一笔」。',
                        textAlign: TextAlign.center,
                        style: t.bodySmall?.copyWith(color: wo.fgMid),
                      ),
                    ],
                  ),
                )
              else
                for (final group in bucketOrder)
                  if ((byBucket[group.code] ?? const []).isNotEmpty) ...[
                    _BucketSection(
                      emoji: group.emoji,
                      label: group.label,
                      holdings: byBucket[group.code]!,
                      onEdit: _openEditor,
                      onDelete: _deleteHolding,
                    ),
                    const SizedBox(height: WoTokens.space3),
                  ],
            ],
          ),
        ),
      ],
    );
  }
}

class _BucketSection extends StatelessWidget {
  const _BucketSection({
    required this.emoji,
    required this.label,
    required this.holdings,
    required this.onEdit,
    required this.onDelete,
  });

  final String emoji;
  final String label;
  final List<WealthHolding> holdings;
  final void Function(WealthHolding) onEdit;
  final void Function(WealthHolding) onDelete;

  @override
  Widget build(BuildContext context) {
    final wo = context.wo;
    final t = Theme.of(context).textTheme;
    final totalVal = holdings.fold(0.0, (s, h) => s + h.marketValue);
    final totalPnl = holdings.fold(0.0, (s, h) => s + h.holdingPnl);

    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Padding(
          padding: const EdgeInsets.symmetric(horizontal: 4, vertical: 4),
          child: Row(
            children: [
              Text('$emoji $label', style: t.titleSmall),
              const SizedBox(width: 6),
              Text(
                '${holdings.length}只',
                style: t.labelSmall?.copyWith(color: wo.fgDim),
              ),
              const Spacer(),
              Text(
                formatYuan(totalVal),
                style: t.titleSmall?.copyWith(fontWeight: FontWeight.w700),
              ),
              const SizedBox(width: 6),
              Text(
                formatYuan(totalPnl, sign: true),
                style: t.labelSmall?.copyWith(
                  color: pnlColor(totalPnl, wo),
                  fontWeight: FontWeight.w600,
                ),
              ),
            ],
          ),
        ),
        for (final h in holdings) ...[
          const SizedBox(height: 6),
          WoCard(
            onTap: () => onEdit(h),
            onLongPress: () => onDelete(h),
            padding: const EdgeInsets.all(WoTokens.space3),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Row(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Expanded(
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Text(
                            h.name,
                            style: t.bodyMedium?.copyWith(
                              fontWeight: FontWeight.w600,
                            ),
                          ),
                          const SizedBox(height: 4),
                          Wrap(
                            spacing: 6,
                            runSpacing: 4,
                            children: [
                              if (h.code != null && h.code!.isNotEmpty)
                                _SmallTag(text: h.code!, bg: wo.bgTint, fg: wo.fgMid),
                              _SmallTag(
                                text: channelLabel(h.channel),
                                bg: wo.bgTint,
                                fg: wo.fgMid,
                              ),
                              _SmallTag(
                                text: shareClassLabel(h.shareClass),
                                bg: h.shareClass == 'class_c'
                                    ? wo.warning.withValues(alpha: 0.16)
                                    : wo.bgTint,
                                fg: h.shareClass == 'class_c'
                                    ? wo.warning
                                    : wo.fgMid,
                              ),
                              if (h.ownerLabel != null &&
                                  h.ownerLabel!.isNotEmpty)
                                _SmallTag(
                                  text: h.ownerLabel!,
                                  bg: wo.accentSoft,
                                  fg: wo.accentDeep,
                                ),
                              if (h.autoDcaActive)
                                _SmallTag(
                                  text: '定投中',
                                  bg: wo.warning.withValues(alpha: 0.16),
                                  fg: wo.warning,
                                ),
                              fundamentalBadge(
                                context,
                                h.fundamentalStatus,
                                compact: true,
                              ),
                              _ThresholdTag(holding: h),
                            ],
                          ),
                        ],
                      ),
                    ),
                    const SizedBox(width: 10),
                    Column(
                      crossAxisAlignment: CrossAxisAlignment.end,
                      children: [
                        Text(
                          formatYuan(h.marketValue),
                          style: t.titleSmall?.copyWith(
                            fontWeight: FontWeight.w700,
                          ),
                        ),
                        const SizedBox(height: 2),
                        Text(
                          '${formatYuan(h.holdingPnl, sign: true)}'
                          '${h.pnlPct != null ? ' (${formatPct(h.pnlPct!, sign: true)})' : ''}',
                          style: t.labelSmall?.copyWith(
                            color: pnlColor(h.holdingPnl, wo),
                            fontWeight: FontWeight.w600,
                          ),
                        ),
                      ],
                    ),
                  ],
                ),
                if (h.fundamentalNote != null &&
                    h.fundamentalNote!.isNotEmpty) ...[
                  const SizedBox(height: 6),
                  Text(
                    '基本面：${h.fundamentalNote}',
                    style: t.labelSmall?.copyWith(
                      color: fundamentalStatusColor(h.fundamentalStatus, wo),
                    ),
                  ),
                ],
                if (h.exitTargetNote != null &&
                    h.exitTargetNote!.isNotEmpty) ...[
                  const SizedBox(height: 4),
                  Text(
                    '退出/策略备注：${h.exitTargetNote}',
                    style: t.labelSmall?.copyWith(color: wo.fgDim),
                  ),
                ],
                const SizedBox(height: 6),
                Row(
                  children: [
                    MemberAvatar(
                      url: h.creatorAvatarUrl,
                      emoji: h.creatorEmoji ?? '👤',
                      size: 16,
                    ),
                    const SizedBox(width: 6),
                    Text(
                      '${h.creatorName ?? '家庭成员'} · 更新于 ${formatDateTimeShort(h.updatedAt)}',
                      style: t.labelSmall?.copyWith(color: wo.fgDim),
                    ),
                    const Spacer(),
                    Text(
                      '长按删除',
                      style: t.labelSmall?.copyWith(color: wo.fgDim),
                    ),
                  ],
                ),
              ],
            ),
          ),
        ],
      ],
    );
  }
}

class _ThresholdTag extends StatelessWidget {
  const _ThresholdTag({required this.holding});

  final WealthHolding holding;

  @override
  Widget build(BuildContext context) {
    final wo = context.wo;
    final defaults = defaultThresholdsForBucket(holding.bucket);
    final tp = holding.takeProfitPct ?? defaults.tp;
    final sl = holding.stopLossPct ?? defaults.sl;
    if (tp == null && sl == null) return const SizedBox.shrink();
    final parts = <String>[
      if (tp != null) '盈+${tp.toStringAsFixed(0)}%',
      if (sl != null) '控${sl.toStringAsFixed(0)}%',
    ];
    return _SmallTag(
      text: parts.join(' / '),
      bg: wo.bgTint,
      fg: wo.fgDim,
    );
  }
}

class _SmallTag extends StatelessWidget {
  const _SmallTag({required this.text, required this.bg, required this.fg});

  final String text;
  final Color bg;
  final Color fg;

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 2),
      decoration: BoxDecoration(
        color: bg,
        borderRadius: BorderRadius.circular(6),
      ),
      child: Text(text, style: TextStyle(fontSize: 11, color: fg)),
    );
  }
}
