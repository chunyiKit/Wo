import 'package:flutter/material.dart';

import '../../../data/models.dart';
import '../../../data/wo_session.dart';
import '../../../theme/wo_tokens.dart';
import '../../../widgets/async_view.dart';
import '../../../widgets/wo_card.dart';
import 'wealth_common.dart';

/// 「总览」Tab：核心市值/盈亏 + 安全垫水位 + 5大类目标配比对比 + 发薪日分配 + 最新AI简报。
class WealthOverviewView extends StatefulWidget {
  const WealthOverviewView({
    super.key,
    required this.refreshSignal,
    required this.onOpenConfig,
    required this.onJumpToBriefings,
    required this.onJumpToHoldings,
  });

  final Listenable refreshSignal;
  final VoidCallback onOpenConfig;
  final VoidCallback onJumpToBriefings;
  final VoidCallback onJumpToHoldings;

  @override
  State<WealthOverviewView> createState() => _WealthOverviewViewState();
}

class _WealthOverviewViewState extends State<WealthOverviewView> {
  late Future<WealthDashboard> _future;
  WealthDashboard? _data;
  bool _loaded = false;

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

  Future<WealthDashboard> _fetch() {
    final session = WoScope.of(context);
    final fid = session.currentFamilyId;
    if (fid == null) return Future.value(_empty);
    return session.api.wealthDashboard(fid);
  }

  void _store(WealthDashboard d) {
    if (mounted) setState(() => _data = d);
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
      final d = await _fetch();
      if (mounted) setState(() => _data = d);
    } catch (_) {
      // 拉取失败保留旧数据，不闪屏。
    }
  }

  @override
  Widget build(BuildContext context) {
    final cached = _data;
    return cached != null
        ? _content(context, cached)
        : AsyncView<WealthDashboard>(
            future: _future,
            onRetry: _retry,
            builder: _content,
          );
  }

  Widget _content(BuildContext context, WealthDashboard d) {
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
          _PortfolioSummaryCard(d: d, onTapHoldings: widget.onJumpToHoldings),
          const SizedBox(height: WoTokens.space3),
          _SafetyCushionCard(d: d, onEditConfig: widget.onOpenConfig),
          const SizedBox(height: WoTokens.space3),
          _AllocationCard(d: d, onEditConfig: widget.onOpenConfig),
          const SizedBox(height: WoTokens.space3),
          _HoldingAlertsCard(
            alerts: d.holdingAlerts,
            onJumpToHoldings: widget.onJumpToHoldings,
          ),
          const SizedBox(height: WoTokens.space3),
          _PaydayPlanCard(d: d),
          if (d.warnings.isNotEmpty) ...[
            const SizedBox(height: WoTokens.space3),
            _WarningsCard(warnings: d.warnings),
          ],
          const SizedBox(height: WoTokens.space3),
          _LatestBriefingCard(
            briefing: d.latestBriefing,
            onJumpToBriefings: widget.onJumpToBriefings,
          ),
        ],
      ),
    );
  }

  static const _empty = WealthDashboard(
    coreTotalValue: 0,
    coreTotalCost: 0,
    coreTotalPnl: 0,
    legacyExitValue: 0,
    legacyExitPnl: 0,
    satelliteValue: 0,
    satellitePnl: 0,
    grandTotalValue: 0,
    grandTotalPnl: 0,
    avgMonthlyExpense: 0,
    safetyCushionTarget: 200000,
    availableLiquidDeposit: 0,
    safetyCushionCovered: false,
    safetyCushionShortfall: 200000,
    monthlyIncome: 0,
    monthlyDebt: 0,
    monthlySurplus: 0,
    accountingInstalled: false,
    retirementInstalled: false,
    buckets: [],
    warnings: [],
    paydayPlan: WealthPaydayPlan(
      monthlySurplus: 0,
      investableAmount: 0,
      safetyTopUp: 0,
      allocations: [],
      note: '',
    ),
    marketTemperature: 'neutral',
    watchlistCount: 0,
    holdingCount: 0,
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

class _PortfolioSummaryCard extends StatelessWidget {
  const _PortfolioSummaryCard({
    required this.d,
    required this.onTapHoldings,
  });

  final WealthDashboard d;
  final VoidCallback onTapHoldings;

  @override
  Widget build(BuildContext context) {
    final wo = context.wo;
    final t = Theme.of(context).textTheme;
    return WoCard(
      color: wo.wealth,
      onTap: onTapHoldings,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              Text('家庭理财总持仓', style: t.titleSmall?.copyWith(color: wo.fgMid)),
              const Spacer(),
              signalBadge(context, d.marketTemperature),
            ],
          ),
          const SizedBox(height: WoTokens.space2),
          Text(
            formatYuan(d.grandTotalValue),
            style: t.headlineMedium?.copyWith(fontWeight: FontWeight.w700),
          ),
          const SizedBox(height: 4),
          Row(
            children: [
              Text('累计盈亏 ', style: t.bodySmall?.copyWith(color: wo.fgMid)),
              Text(
                formatYuan(d.grandTotalPnl, sign: true),
                style: t.bodyMedium?.copyWith(
                  color: pnlColor(d.grandTotalPnl, wo),
                  fontWeight: FontWeight.w700,
                ),
              ),
              if (d.corePnlPct != null) ...[
                const SizedBox(width: 8),
                Text(
                  '核心池 ${formatPct(d.corePnlPct!, sign: true)}',
                  style: t.bodySmall?.copyWith(color: wo.fgMid),
                ),
              ],
            ],
          ),
          const SizedBox(height: WoTokens.space3),
          Row(
            children: [
              Expanded(
                child: _MiniStat(
                  label: '核心投资池',
                  value: formatWan(d.coreTotalValue),
                  sub: formatYuan(d.coreTotalPnl, sign: true),
                  subColor: pnlColor(d.coreTotalPnl, wo),
                ),
              ),
              Expanded(
                child: _MiniStat(
                  label: '旧仓过渡区',
                  value: formatWan(d.legacyExitValue),
                  sub: formatYuan(d.legacyExitPnl, sign: true),
                  subColor: pnlColor(d.legacyExitPnl, wo),
                ),
              ),
              Expanded(
                child: _MiniStat(
                  label: '独立个股仓',
                  value: formatWan(d.satelliteValue),
                  sub: formatYuan(d.satellitePnl, sign: true),
                  subColor: pnlColor(d.satellitePnl, wo),
                ),
              ),
            ],
          ),
        ],
      ),
    );
  }
}

class _MiniStat extends StatelessWidget {
  const _MiniStat({
    required this.label,
    required this.value,
    required this.sub,
    required this.subColor,
  });

  final String label;
  final String value;
  final String sub;
  final Color subColor;

  @override
  Widget build(BuildContext context) {
    final wo = context.wo;
    final t = Theme.of(context).textTheme;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(label, style: t.labelSmall?.copyWith(color: wo.fgDim)),
        const SizedBox(height: 2),
        Text(value, style: t.titleSmall?.copyWith(fontWeight: FontWeight.w700)),
        Text(sub, style: t.labelSmall?.copyWith(color: subColor)),
      ],
    );
  }
}

class _SafetyCushionCard extends StatelessWidget {
  const _SafetyCushionCard({
    required this.d,
    required this.onEditConfig,
  });

  final WealthDashboard d;
  final VoidCallback onEditConfig;

  @override
  Widget build(BuildContext context) {
    final wo = context.wo;
    final t = Theme.of(context).textTheme;
    final ratio = d.safetyCushionTarget > 0
        ? (d.availableLiquidDeposit / d.safetyCushionTarget).clamp(0.0, 1.0)
        : 1.0;
    final statusColor = d.safetyCushionCovered ? wealthGreen : wo.warning;

    return WoCard(
      onTap: onEditConfig,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              const Text('🛡️ ', style: TextStyle(fontSize: 16)),
              Text('家庭安全垫水位', style: t.titleSmall),
              const Spacer(),
              Text(
                d.safetyCushionCovered
                    ? '已达标 ✓'
                    : '差 ${formatYuan(d.safetyCushionShortfall)}',
                style: t.labelMedium?.copyWith(
                  color: statusColor,
                  fontWeight: FontWeight.w700,
                ),
              ),
            ],
          ),
          const SizedBox(height: WoTokens.space2),
          ClipRRect(
            borderRadius: BorderRadius.circular(999),
            child: LinearProgressIndicator(
              value: ratio,
              minHeight: 8,
              backgroundColor: wo.bgTint,
              color: statusColor,
            ),
          ),
          const SizedBox(height: WoTokens.space2),
          Text(
            '可用活钱 ${formatWan(d.availableLiquidDeposit)} / 目标 ${formatWan(d.safetyCushionTarget)}'
            '（应急 ${formatWan(d.config.emergencyFundTarget)} + ${d.config.livingExpenseMonths}个月开支，月均 ${formatYuan(d.avgMonthlyExpense)}）',
            style: t.bodySmall?.copyWith(color: wo.fgMid),
          ),
          if (!d.retirementInstalled || !d.accountingInstalled) ...[
            const SizedBox(height: 4),
            Text(
              '提示：启用「记账」和「退休倒计时」插件可自动联动月均开支、活期存款与月结余。',
              style: t.labelSmall?.copyWith(color: wo.fgDim),
            ),
          ],
        ],
      ),
    );
  }
}

class _AllocationCard extends StatelessWidget {
  const _AllocationCard({
    required this.d,
    required this.onEditConfig,
  });

  final WealthDashboard d;
  final VoidCallback onEditConfig;

  @override
  Widget build(BuildContext context) {
    final wo = context.wo;
    final t = Theme.of(context).textTheme;
    return WoCard(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              Text('大类配置 vs 目标比例', style: t.titleSmall),
              const Spacer(),
              WoTextButton(
                onPressed: onEditConfig,
                child: const Text('调整比例'),
              ),
            ],
          ),
          if (d.buckets.isEmpty)
            Text('暂未配置核心大类比例', style: t.bodySmall?.copyWith(color: wo.fgDim))
          else
            for (final b in d.buckets) ...[
              const SizedBox(height: WoTokens.space2),
              Row(
                children: [
                  Text('${b.emoji} ${b.label}', style: t.bodyMedium),
                  const SizedBox(width: 6),
                  if (b.needsRebalance)
                    Container(
                      padding: const EdgeInsets.symmetric(
                        horizontal: 6,
                        vertical: 1,
                      ),
                      decoration: BoxDecoration(
                        color: wo.warning.withValues(alpha: 0.16),
                        borderRadius: BorderRadius.circular(999),
                      ),
                      child: Text(
                        b.driftPct > 0 ? '超配' : '低配',
                        style: TextStyle(
                          fontSize: 10,
                          color: wo.warning,
                          fontWeight: FontWeight.w600,
                        ),
                      ),
                    ),
                  const Spacer(),
                  Text(
                    '${b.actualPct.toStringAsFixed(1)}% / ${b.targetPct.toStringAsFixed(0)}%',
                    style: t.bodySmall?.copyWith(
                      fontWeight: FontWeight.w600,
                      color: b.needsRebalance ? wo.warning : wo.fg,
                    ),
                  ),
                ],
              ),
              const SizedBox(height: 4),
              Stack(
                children: [
                  ClipRRect(
                    borderRadius: BorderRadius.circular(999),
                    child: LinearProgressIndicator(
                      value: (b.actualPct / 100).clamp(0.0, 1.0),
                      minHeight: 7,
                      backgroundColor: wo.bgTint,
                      color: signalColor(b.signalLevel, wo),
                    ),
                  ),
                ],
              ),
              const SizedBox(height: 2),
              Row(
                children: [
                  Text(
                    '当前 ${formatYuan(b.actualValue)}（${b.holdingCount}只）',
                    style: t.labelSmall?.copyWith(color: wo.fgDim),
                  ),
                  const Spacer(),
                  Text(
                    '偏离 ${formatPct(b.driftPct, sign: true)}',
                    style: t.labelSmall?.copyWith(color: wo.fgDim),
                  ),
                ],
              ),
            ],
        ],
      ),
    );
  }
}

class _PaydayPlanCard extends StatelessWidget {
  const _PaydayPlanCard({required this.d});

  final WealthDashboard d;

  @override
  Widget build(BuildContext context) {
    final wo = context.wo;
    final t = Theme.of(context).textTheme;
    final plan = d.paydayPlan;
    return WoCard(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              const Text('💰 ', style: TextStyle(fontSize: 16)),
              Text('本月发薪日无痛再平衡建议', style: t.titleSmall),
              const Spacer(),
              Text(
                '月结余 ${formatYuan(plan.monthlySurplus)}',
                style: t.labelMedium?.copyWith(color: wo.fgMid),
              ),
            ],
          ),
          const SizedBox(height: 6),
          Text(plan.note, style: t.bodySmall?.copyWith(color: wo.fgMid)),
          if (plan.safetyTopUp > 0) ...[
            const SizedBox(height: WoTokens.space2),
            Row(
              children: [
                Text('🛡️ 优先补安全垫', style: t.bodyMedium),
                const Spacer(),
                Text(
                  formatYuan(plan.safetyTopUp),
                  style: t.bodyMedium?.copyWith(
                    fontWeight: FontWeight.w700,
                    color: wo.warning,
                  ),
                ),
              ],
            ),
          ],
          for (final item in plan.allocations) ...[
            const Divider(height: 16),
            Row(
              children: [
                Text('${item.emoji} ${item.label}', style: t.bodyMedium),
                const SizedBox(width: 6),
                signalBadge(context, item.signalLevel, compact: true),
                const Spacer(),
                Text(
                  formatYuan(item.suggestedAmount),
                  style: t.titleSmall?.copyWith(
                    fontWeight: FontWeight.w700,
                    color: wo.accent,
                  ),
                ),
              ],
            ),
            const SizedBox(height: 2),
            Text(item.reason, style: t.labelSmall?.copyWith(color: wo.fgDim)),
          ],
        ],
      ),
    );
  }
}

class _HoldingAlertsCard extends StatelessWidget {
  const _HoldingAlertsCard({
    required this.alerts,
    required this.onJumpToHoldings,
  });

  final List<WealthHoldingAlert> alerts;
  final VoidCallback onJumpToHoldings;

  @override
  Widget build(BuildContext context) {
    final wo = context.wo;
    final t = Theme.of(context).textTheme;

    if (alerts.isEmpty) {
      return WoCard(
        onTap: onJumpToHoldings,
        child: Row(
          children: [
            const Text('🎯 ', style: TextStyle(fontSize: 16)),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text('止盈 / 止损与基本面风控', style: t.titleSmall),
                  const SizedBox(height: 2),
                  Text(
                    '当前所有持仓均未触发止盈或基本面止损线，按既定慢节奏持有即可。',
                    style: t.bodySmall?.copyWith(color: wo.fgMid),
                  ),
                ],
              ),
            ),
            const SizedBox(width: 8),
            Container(
              padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
              decoration: BoxDecoration(
                color: wealthGreen.withValues(alpha: 0.14),
                borderRadius: BorderRadius.circular(999),
              ),
              child: const Text(
                '一切正常',
                style: TextStyle(
                  color: wealthGreen,
                  fontSize: 11,
                  fontWeight: FontWeight.w600,
                ),
              ),
            ),
          ],
        ),
      );
    }

    return WoCard(
      onTap: onJumpToHoldings,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              const Text('🎯 ', style: TextStyle(fontSize: 16)),
              Text('止盈 / 止损与风控信号（${alerts.length}）', style: t.titleSmall),
              const Spacer(),
              Text('查看持仓', style: t.labelSmall?.copyWith(color: wo.fgDim)),
            ],
          ),
          for (final a in alerts) ...[
            const SizedBox(height: WoTokens.space2),
            Container(
              padding: const EdgeInsets.all(WoTokens.space2),
              decoration: BoxDecoration(
                color: alertSeverityColor(a.severity, wo).withValues(alpha: 0.08),
                borderRadius: BorderRadius.circular(12),
                border: Border.all(
                  color:
                      alertSeverityColor(a.severity, wo).withValues(alpha: 0.3),
                  width: 0.8,
                ),
              ),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Row(
                    children: [
                      Container(
                        padding: const EdgeInsets.symmetric(
                          horizontal: 6,
                          vertical: 2,
                        ),
                        decoration: BoxDecoration(
                          color: alertSeverityColor(a.severity, wo)
                              .withValues(alpha: 0.18),
                          borderRadius: BorderRadius.circular(6),
                        ),
                        child: Text(
                          alertKindLabel(a.kind),
                          style: TextStyle(
                            color: alertSeverityColor(a.severity, wo),
                            fontSize: 11,
                            fontWeight: FontWeight.w700,
                          ),
                        ),
                      ),
                      const SizedBox(width: 6),
                      fundamentalBadge(
                        context,
                        a.fundamentalStatus,
                        compact: true,
                      ),
                      const Spacer(),
                      if (a.pnlPct != null)
                        Text(
                          formatPct(a.pnlPct!, sign: true),
                          style: t.labelSmall?.copyWith(
                            color: pnlColor(a.pnlPct!, wo),
                            fontWeight: FontWeight.w700,
                          ),
                        ),
                    ],
                  ),
                  const SizedBox(height: 6),
                  Text(
                    a.title,
                    style: t.bodySmall?.copyWith(fontWeight: FontWeight.w700),
                  ),
                  const SizedBox(height: 2),
                  Text(
                    a.detail,
                    style: t.labelSmall?.copyWith(color: wo.fgMid),
                  ),
                  if (a.suggestedAction.isNotEmpty) ...[
                    const SizedBox(height: 4),
                    Text(
                      '建议：${a.suggestedAction}',
                      style: t.labelSmall?.copyWith(
                        color: alertSeverityColor(a.severity, wo),
                        fontWeight: FontWeight.w600,
                      ),
                    ),
                  ],
                ],
              ),
            ),
          ],
        ],
      ),
    );
  }
}

class _WarningsCard extends StatelessWidget {
  const _WarningsCard({required this.warnings});

  final List<WealthHoldingWarning> warnings;

  @override
  Widget build(BuildContext context) {
    final wo = context.wo;
    final t = Theme.of(context).textTheme;
    return WoCard(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text('持仓体检提醒（${warnings.length}）', style: t.titleSmall),
          for (final w in warnings) ...[
            const SizedBox(height: WoTokens.space2),
            Row(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Icon(
                  w.severity == 'warning'
                      ? Icons.warning_amber_rounded
                      : Icons.info_outline,
                  size: 18,
                  color: w.severity == 'warning' ? wo.warning : wo.accent,
                ),
                const SizedBox(width: 8),
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(
                        w.title,
                        style: t.bodySmall?.copyWith(fontWeight: FontWeight.w600),
                      ),
                      Text(
                        w.detail,
                        style: t.labelSmall?.copyWith(color: wo.fgDim),
                      ),
                    ],
                  ),
                ),
              ],
            ),
          ],
        ],
      ),
    );
  }
}

class _LatestBriefingCard extends StatelessWidget {
  const _LatestBriefingCard({
    required this.briefing,
    required this.onJumpToBriefings,
  });

  final WealthBriefing? briefing;
  final VoidCallback onJumpToBriefings;

  @override
  Widget build(BuildContext context) {
    final wo = context.wo;
    final t = Theme.of(context).textTheme;
    final b = briefing;
    return WoCard(
      onTap: onJumpToBriefings,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              const Text('🤖 ', style: TextStyle(fontSize: 16)),
              Text('最新 AI 宏观研报', style: t.titleSmall),
              const Spacer(),
              Text(
                b == null ? '去查看' : '${b.modelName} · ${formatDateTimeShort(b.createdAt)}',
                style: t.labelSmall?.copyWith(color: wo.fgDim),
              ),
            ],
          ),
          const SizedBox(height: WoTokens.space2),
          if (b == null)
            Text(
              '还没有收到 AI 研报。你可以用 Mac 端 Antigravity 同步推送，或在「研报日志」页用家庭 AI 即时生成。',
              style: t.bodySmall?.copyWith(color: wo.fgMid),
            )
          else ...[
            Text(
              b.title,
              style: t.titleSmall?.copyWith(fontWeight: FontWeight.w700),
            ),
            const SizedBox(height: 4),
            Text(
              b.summary,
              maxLines: 3,
              overflow: TextOverflow.ellipsis,
              style: t.bodySmall?.copyWith(color: wo.fgMid),
            ),
          ],
        ],
      ),
    );
  }
}
