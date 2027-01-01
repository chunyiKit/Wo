import 'dart:math' as math;

import 'package:flutter/material.dart';

import '../../../data/models.dart';
import '../../../theme/wo_tokens.dart';
import '../../../widgets/wo_card.dart';
import 'accounting_analysis_view.dart';
import 'expense_categories.dart';

/// 将后端年度分类汇总转为展示列表（按金额降序）；未知分类合并归入「其他」。
List<CategoryExpenseBreakdown> buildAnnualCategoryBreakdown(
  List<AccountingCategoryTotal> items, {
  List<ExpenseCategory> categories = expenseCategories,
}) {
  final totals = <String, double>{};
  final counts = <String, int>{};
  final knownCodes = categories.map((item) => item.code).toSet();
  for (final item in items) {
    if (item.total <= 0) continue;
    final code = knownCodes.contains(item.category) ? item.category : 'other';
    totals.update(code, (v) => v + item.total, ifAbsent: () => item.total);
    counts.update(code, (v) => v + item.count, ifAbsent: () => item.count);
  }
  final grandTotal = totals.values.fold<double>(0, (sum, v) => sum + v);
  if (grandTotal <= 0) return const [];

  const other = ExpenseCategory('other', '其他', '💰');
  final allCategories = [...categories, other];
  final result = <CategoryExpenseBreakdown>[
    for (final category in allCategories)
      if ((totals[category.code] ?? 0) > 0)
        CategoryExpenseBreakdown(
          category: category,
          amount: totals[category.code]!,
          count: counts[category.code]!,
          fraction: totals[category.code]! / grandTotal,
        ),
  ];
  result.sort((a, b) => b.amount.compareTo(a.amount));
  return result;
}

/// 金额格式化：支持千分位与负号，整数省略 `.00`。
String formatAnnualMoney(double value) {
  final neg = value < 0;
  final abs = value.abs();
  final whole = abs == abs.roundToDouble();
  final raw = whole ? abs.toInt().toString() : abs.toStringAsFixed(2);
  final grouped = _groupDigits(raw);
  return '${neg ? '−' : ''}¥$grouped';
}

String _groupDigits(String numText) {
  final dot = numText.indexOf('.');
  final intPart = dot == -1 ? numText : numText.substring(0, dot);
  final frac = dot == -1 ? '' : numText.substring(dot);
  final buf = StringBuffer();
  for (var i = 0; i < intPart.length; i++) {
    if (i > 0 && (intPart.length - i) % 3 == 0) buf.write(',');
    buf.write(intPart[i]);
  }
  return '$buf$frac';
}

String _percent(double value) => '${(value * 100).toStringAsFixed(1)}%';

/// 记账「年度」视角：年度预算总览 + 核心指标 + 12 个月趋势/达标对比 + 年度分类占比。
class AccountingAnnualView extends StatelessWidget {
  const AccountingAnnualView({
    super.key,
    required this.summary,
    this.categories = expenseCategories,
    required this.onEditBudget,
    required this.onSelectMonth,
  });

  final AccountingAnnualSummary summary;
  final List<ExpenseCategory> categories;
  final VoidCallback onEditBudget;
  final void Function(int year, int month) onSelectMonth;

  AccountingMonthTotal? get _peakMonth {
    AccountingMonthTotal? peak;
    for (final m in summary.months) {
      if (m.count <= 0) continue;
      if (peak == null || m.total > peak.total) peak = m;
    }
    return peak;
  }

  @override
  Widget build(BuildContext context) {
    final activeMonths =
        summary.months.where((m) => m.count > 0).toList(growable: false);
    final categoryBreakdown = buildAnnualCategoryBreakdown(
      summary.categories,
      categories: categories,
    );

    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        _AnnualHeroCard(summary: summary, onEditBudget: onEditBudget),
        const SizedBox(height: WoTokens.space4),
        if (summary.transactionCount == 0)
          _EmptyAnnualCard(year: summary.year)
        else ...[
          _AnnualMetricsCard(summary: summary, peakMonth: _peakMonth),
          const SizedBox(height: WoTokens.space4),
          _MonthlyTrendCard(
            summary: summary,
            activeMonths: activeMonths,
            onSelectMonth: onSelectMonth,
          ),
          if (categoryBreakdown.isNotEmpty) ...[
            const SizedBox(height: WoTokens.space4),
            _AnnualCategoryCard(
              yearTotal: summary.yearTotal,
              breakdown: categoryBreakdown,
            ),
          ],
        ],
      ],
    );
  }
}

class _AnnualHeroCard extends StatelessWidget {
  const _AnnualHeroCard({
    required this.summary,
    required this.onEditBudget,
  });

  final AccountingAnnualSummary summary;
  final VoidCallback onEditBudget;

  @override
  Widget build(BuildContext context) {
    final wo = context.wo;
    final t = Theme.of(context).textTheme;
    final annualBudget = summary.annualBudget;
    final monthlyBudget = summary.monthlyBudget;
    final remaining = summary.remaining;

    Color? remainingColor;
    var progressColor = wo.accent;
    if (annualBudget != null && annualBudget > 0 && remaining != null) {
      final ratio = remaining / annualBudget;
      if (ratio < 0.1) {
        remainingColor = wo.danger;
        progressColor = wo.danger;
      } else if (ratio < 0.4) {
        remainingColor = wo.warning;
        progressColor = wo.warning;
      }
    }

    final isOverspent = remaining != null && remaining < 0;

    return WoCard(
      color: wo.money,
      padding: const EdgeInsets.all(WoTokens.space6),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            '${summary.year}年总支出',
            style: t.labelMedium?.copyWith(color: wo.fgMid),
          ),
          const SizedBox(height: WoTokens.space1),
          FittedBox(
            fit: BoxFit.scaleDown,
            alignment: Alignment.centerLeft,
            child: Text(
              formatAnnualMoney(summary.yearTotal),
              style: t.displaySmall?.copyWith(
                fontWeight: FontWeight.w400,
                fontSize: 38,
                letterSpacing: -1,
              ),
            ),
          ),
          const SizedBox(height: WoTokens.space2),
          Wrap(
            spacing: WoTokens.space4,
            runSpacing: WoTokens.space1,
            children: [
              _SplitStat(label: '预算内', value: summary.budgetedTotal),
              _SplitStat(label: '预算外', value: summary.excludedTotal),
            ],
          ),
          if (annualBudget != null && annualBudget > 0) ...[
            const SizedBox(height: WoTokens.space4),
            Row(
              children: [
                Text(
                  '年度预算执行',
                  style: t.labelSmall?.copyWith(color: wo.fgMid),
                ),
                const Spacer(),
                Text(
                  summary.budgetedTotal > annualBudget
                      ? '已超支 ${_percent((summary.budgetedTotal - annualBudget) / annualBudget)}'
                      : '已用 ${_percent(summary.budgetedTotal / annualBudget)}',
                  style: t.labelSmall?.copyWith(
                    color: summary.budgetedTotal > annualBudget
                        ? wo.danger
                        : wo.fgMid,
                    fontWeight: FontWeight.w600,
                  ),
                ),
              ],
            ),
            const SizedBox(height: 6),
            ClipRRect(
              borderRadius: BorderRadius.circular(999),
              child: LinearProgressIndicator(
                key: const ValueKey('accounting-annual-progress'),
                value: (summary.budgetedTotal / annualBudget).clamp(0.0, 1.0),
                minHeight: 8,
                backgroundColor: wo.bg.withValues(alpha: 0.45),
                color: progressColor,
              ),
            ),
          ],
          const SizedBox(height: WoTokens.space4),
          Row(
            children: [
              Expanded(
                child: _StatItem(
                  label: '年度预算',
                  value: annualBudget == null
                      ? '未设置'
                      : formatAnnualMoney(annualBudget),
                  subLabel: monthlyBudget == null
                      ? null
                      : '月预算 ${formatAnnualMoney(monthlyBudget)} × 12',
                ),
              ),
              Expanded(
                child: _StatItem(
                  label: isOverspent ? '年度超支' : '年度剩余',
                  value: remaining == null
                      ? '—'
                      : formatAnnualMoney(
                          isOverspent ? -remaining : remaining,
                        ),
                  valueColor: remainingColor,
                ),
              ),
              WoIconButton(
                tooltip: '设置预算',
                icon: Icon(Icons.tune, color: wo.fgMid),
                onPressed: onEditBudget,
              ),
            ],
          ),
        ],
      ),
    );
  }
}

class _SplitStat extends StatelessWidget {
  const _SplitStat({required this.label, required this.value});

  final String label;
  final double value;

  @override
  Widget build(BuildContext context) {
    final wo = context.wo;
    final t = Theme.of(context).textTheme;
    return Row(
      mainAxisSize: MainAxisSize.min,
      children: [
        Text(label, style: t.labelMedium?.copyWith(color: wo.fgMid)),
        const SizedBox(width: 4),
        Text(
          formatAnnualMoney(value),
          style: t.labelMedium?.copyWith(fontWeight: FontWeight.w700),
        ),
      ],
    );
  }
}

class _StatItem extends StatelessWidget {
  const _StatItem({
    required this.label,
    required this.value,
    this.subLabel,
    this.valueColor,
  });

  final String label;
  final String value;
  final String? subLabel;
  final Color? valueColor;

  @override
  Widget build(BuildContext context) {
    final wo = context.wo;
    final t = Theme.of(context).textTheme;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(label, style: t.labelSmall?.copyWith(color: wo.fgMid)),
        const SizedBox(height: 2),
        Text(
          value,
          style: t.titleMedium?.copyWith(
            fontWeight: FontWeight.w700,
            color: valueColor,
          ),
        ),
        if (subLabel != null) ...[
          const SizedBox(height: 2),
          Text(
            subLabel!,
            style: t.labelSmall?.copyWith(color: wo.fgMid, fontSize: 11),
          ),
        ],
      ],
    );
  }
}

class _AnnualMetricsCard extends StatelessWidget {
  const _AnnualMetricsCard({
    required this.summary,
    required this.peakMonth,
  });

  final AccountingAnnualSummary summary;
  final AccountingMonthTotal? peakMonth;

  @override
  Widget build(BuildContext context) {
    final wo = context.wo;
    final hasBudget =
        summary.monthlyBudget != null && summary.monthlyBudget! > 0;
    final peak = peakMonth;

    return WoCard(
      padding: const EdgeInsets.all(WoTokens.space4),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Expanded(
            child: _MetricCell(
              label: '月均支出',
              value: formatAnnualMoney(summary.monthlyAverage),
              sub: '共 ${summary.activeMonths} 个记账月',
            ),
          ),
          Expanded(
            child: _MetricCell(
              label: '记账笔数',
              value: '${summary.transactionCount} 笔',
              sub: peak == null ? '—' : '峰值 ${peak.month}月',
            ),
          ),
          Expanded(
            child: hasBudget
                ? _MetricCell(
                    label: '月度达标',
                    value:
                        '${summary.withinBudgetMonths}/${summary.activeMonths} 月',
                    sub: summary.overBudgetMonths > 0
                        ? '超支 ${summary.overBudgetMonths} 个月'
                        : '全部在预算内',
                    subColor:
                        summary.overBudgetMonths > 0 ? wo.danger : wo.fgMid,
                  )
                : _MetricCell(
                    label: '最高月份',
                    value: peak == null ? '—' : '${peak.month}月',
                    sub: peak == null ? '—' : formatAnnualMoney(peak.total),
                  ),
          ),
        ],
      ),
    );
  }
}

class _MetricCell extends StatelessWidget {
  const _MetricCell({
    required this.label,
    required this.value,
    required this.sub,
    this.subColor,
  });

  final String label;
  final String value;
  final String sub;
  final Color? subColor;

  @override
  Widget build(BuildContext context) {
    final wo = context.wo;
    final t = Theme.of(context).textTheme;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(label, style: t.labelSmall?.copyWith(color: wo.fgMid)),
        const SizedBox(height: 4),
        FittedBox(
          fit: BoxFit.scaleDown,
          alignment: Alignment.centerLeft,
          child: Text(
            value,
            style: t.titleSmall?.copyWith(fontWeight: FontWeight.w700),
          ),
        ),
        const SizedBox(height: 2),
        Text(
          sub,
          style: t.labelSmall?.copyWith(
            color: subColor ?? wo.fgDim,
            fontSize: 11,
          ),
          maxLines: 1,
          overflow: TextOverflow.ellipsis,
        ),
      ],
    );
  }
}

class _MonthlyTrendCard extends StatelessWidget {
  const _MonthlyTrendCard({
    required this.summary,
    required this.activeMonths,
    required this.onSelectMonth,
  });

  final AccountingAnnualSummary summary;
  final List<AccountingMonthTotal> activeMonths;
  final void Function(int year, int month) onSelectMonth;

  @override
  Widget build(BuildContext context) {
    final wo = context.wo;
    final t = Theme.of(context).textTheme;
    final monthlyBudget = summary.monthlyBudget;
    final hasBudget = monthlyBudget != null && monthlyBudget > 0;

    return WoCard(
      padding: const EdgeInsets.all(WoTokens.space5),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              Text(
                '月度支出趋势',
                style: t.titleMedium?.copyWith(fontWeight: FontWeight.w700),
              ),
              const Spacer(),
              if (hasBudget)
                Row(
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    Container(
                      width: 12,
                      height: 2,
                      color: wo.warning,
                    ),
                    const SizedBox(width: 4),
                    Text(
                      '月预算 ${formatAnnualMoney(monthlyBudget)}',
                      style: t.labelSmall?.copyWith(color: wo.fgMid),
                    ),
                  ],
                ),
            ],
          ),
          const SizedBox(height: WoTokens.space4),
          Semantics(
            label: '${summary.year}年1至12月支出趋势柱状图',
            image: true,
            child: SizedBox(
              height: 156,
              width: double.infinity,
              child: CustomPaint(
                key: const ValueKey('accounting-annual-chart'),
                painter: _MonthlyBarChartPainter(
                  months: summary.months,
                  monthlyBudget: hasBudget ? monthlyBudget : null,
                  barColor: wo.accent,
                  overBudgetColor: wo.danger,
                  emptyBarColor: wo.bgTint,
                  budgetLineColor: wo.warning,
                  axisColor: wo.hairline,
                  labelStyle: t.labelSmall?.copyWith(
                        color: wo.fgDim,
                        fontSize: 11,
                      ) ??
                      TextStyle(color: wo.fgDim, fontSize: 11),
                ),
              ),
            ),
          ),
          const SizedBox(height: WoTokens.space4),
          Divider(height: 1, color: wo.hairline),
          const SizedBox(height: WoTokens.space2),
          for (var i = 0; i < activeMonths.length; i++) ...[
            _MonthRow(
              item: activeMonths[i],
              monthlyBudget: hasBudget ? monthlyBudget : null,
              onTap: () => onSelectMonth(summary.year, activeMonths[i].month),
            ),
            if (i != activeMonths.length - 1)
              Divider(height: 1, color: wo.hairline),
          ],
        ],
      ),
    );
  }
}

class _MonthRow extends StatelessWidget {
  const _MonthRow({
    required this.item,
    required this.monthlyBudget,
    required this.onTap,
  });

  final AccountingMonthTotal item;
  final double? monthlyBudget;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    final wo = context.wo;
    final t = Theme.of(context).textTheme;
    final budget = monthlyBudget;
    final isOver = budget != null && item.budgetedTotal > budget;

    String? budgetText;
    Color? budgetColor;
    if (budget != null) {
      final diff = budget - item.budgetedTotal;
      if (diff < 0) {
        budgetText = '超支 ${formatAnnualMoney(-diff)}';
        budgetColor = wo.danger;
      } else {
        budgetText = '余 ${formatAnnualMoney(diff)}';
        budgetColor = (diff / budget) < 0.1
            ? wo.danger
            : (diff / budget) < 0.4
                ? wo.warning
                : wo.fgMid;
      }
    }

    return InkWell(
      key: ValueKey('annual-month-row-${item.month}'),
      borderRadius: BorderRadius.circular(12),
      onTap: onTap,
      child: Padding(
        padding: const EdgeInsets.symmetric(vertical: WoTokens.space3),
        child: Row(
          children: [
            Container(
              width: 40,
              height: 36,
              alignment: Alignment.center,
              decoration: BoxDecoration(
                color: isOver ? wo.danger.withValues(alpha: 0.12) : wo.money,
                borderRadius: BorderRadius.circular(10),
              ),
              child: Text(
                '${item.month}月',
                style: t.labelMedium?.copyWith(
                  fontWeight: FontWeight.w700,
                  color: isOver ? wo.danger : wo.fg,
                ),
              ),
            ),
            const SizedBox(width: WoTokens.space3),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    item.excludedTotal > 0
                        ? '${item.count} 笔 · 预算外 ${formatAnnualMoney(item.excludedTotal)}'
                        : '${item.count} 笔支出',
                    style: t.bodySmall?.copyWith(color: wo.fgMid),
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                  ),
                  if (budgetText != null) ...[
                    const SizedBox(height: 2),
                    Text(
                      budgetText,
                      style: t.labelSmall?.copyWith(
                        color: budgetColor,
                        fontWeight: isOver ? FontWeight.w700 : FontWeight.w500,
                      ),
                    ),
                  ],
                ],
              ),
            ),
            const SizedBox(width: WoTokens.space2),
            Text(
              formatAnnualMoney(item.total),
              style: t.titleSmall?.copyWith(fontWeight: FontWeight.w700),
            ),
            const SizedBox(width: 2),
            Icon(Icons.chevron_right, size: 18, color: wo.fgDim),
          ],
        ),
      ),
    );
  }
}

class _MonthlyBarChartPainter extends CustomPainter {
  const _MonthlyBarChartPainter({
    required this.months,
    required this.monthlyBudget,
    required this.barColor,
    required this.overBudgetColor,
    required this.emptyBarColor,
    required this.budgetLineColor,
    required this.axisColor,
    required this.labelStyle,
  });

  final List<AccountingMonthTotal> months;
  final double? monthlyBudget;
  final Color barColor;
  final Color overBudgetColor;
  final Color emptyBarColor;
  final Color budgetLineColor;
  final Color axisColor;
  final TextStyle labelStyle;

  @override
  void paint(Canvas canvas, Size size) {
    const topPad = 12.0;
    const bottomLabelH = 22.0;
    final chartH = math.max(1.0, size.height - topPad - bottomLabelH);
    final baselineY = topPad + chartH;

    // 补齐 1~12 月映射，避免后端数据缺失时错位。
    final byMonth = {for (final m in months) m.month: m};
    var maxValue = monthlyBudget ?? 0.0;
    for (var m = 1; m <= 12; m++) {
      final total = byMonth[m]?.total ?? 0;
      if (total > maxValue) maxValue = total;
    }
    final ceiling = maxValue > 0 ? maxValue * 1.12 : 1.0;

    // 底轴线。
    canvas.drawLine(
      Offset(0, baselineY),
      Offset(size.width, baselineY),
      Paint()
        ..color = axisColor
        ..strokeWidth = 1,
    );

    // 12 根柱子 + 月份数字标签。
    final slotW = size.width / 12;
    final barW = math.min(16.0, math.max(8.0, slotW * 0.56));
    for (var idx = 0; idx < 12; idx++) {
      final month = idx + 1;
      final item = byMonth[month];
      final total = item?.total ?? 0.0;
      final budgeted = item?.budgetedTotal ?? 0.0;
      final centerX = slotW * idx + slotW / 2;

      final isOver = monthlyBudget != null && budgeted > monthlyBudget!;
      final rawH = total > 0 ? (total / ceiling) * chartH : 3.0;
      final barH = total > 0 ? math.max(4.0, rawH) : 3.0;
      final rect = RRect.fromRectAndCorners(
        Rect.fromLTWH(centerX - barW / 2, baselineY - barH, barW, barH),
        topLeft: const Radius.circular(4),
        topRight: const Radius.circular(4),
      );
      canvas.drawRRect(
        rect,
        Paint()
          ..color = total <= 0
              ? emptyBarColor
              : (isOver ? overBudgetColor : barColor),
      );

      final tp = TextPainter(
        text: TextSpan(text: '$month', style: labelStyle),
        textDirection: TextDirection.ltr,
      )..layout();
      tp.paint(
        canvas,
        Offset(centerX - tp.width / 2, baselineY + 6),
      );
    }

    // 月预算水平虚线（绘制在柱子上方以便直观判断是否超线）。
    if (monthlyBudget != null && monthlyBudget! > 0) {
      final y = baselineY - (monthlyBudget! / ceiling) * chartH;
      final dashPaint = Paint()
        ..color = budgetLineColor
        ..strokeWidth = 1.5;
      const dashW = 5.0;
      const gapW = 4.0;
      var x = 0.0;
      while (x < size.width) {
        final endX = math.min(x + dashW, size.width);
        canvas.drawLine(Offset(x, y), Offset(endX, y), dashPaint);
        x += dashW + gapW;
      }
    }
  }

  @override
  bool shouldRepaint(covariant _MonthlyBarChartPainter oldDelegate) => true;
}

class _AnnualCategoryCard extends StatelessWidget {
  const _AnnualCategoryCard({
    required this.yearTotal,
    required this.breakdown,
  });

  final double yearTotal;
  final List<CategoryExpenseBreakdown> breakdown;

  @override
  Widget build(BuildContext context) {
    final wo = context.wo;
    final t = Theme.of(context).textTheme;
    return WoCard(
      padding: const EdgeInsets.all(WoTokens.space5),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            '年度分类占比',
            style: t.titleMedium?.copyWith(fontWeight: FontWeight.w700),
          ),
          const SizedBox(height: WoTokens.space5),
          Center(
            child: Semantics(
              label: '年度分类支出饼图，总支出${formatAnnualMoney(yearTotal)}',
              image: true,
              child: SizedBox.square(
                dimension: 180,
                child: Stack(
                  alignment: Alignment.center,
                  children: [
                    CustomPaint(
                      key: const ValueKey('accounting-annual-pie'),
                      size: const Size.square(180),
                      painter: _AnnualPiePainter(breakdown),
                    ),
                    Padding(
                      padding: const EdgeInsets.symmetric(horizontal: 24),
                      child: Column(
                        mainAxisSize: MainAxisSize.min,
                        children: [
                          Text(
                            '年度支出',
                            style: t.labelMedium?.copyWith(color: wo.fgMid),
                          ),
                          const SizedBox(height: WoTokens.space1),
                          FittedBox(
                            fit: BoxFit.scaleDown,
                            child: Text(
                              formatAnnualMoney(yearTotal),
                              style: t.titleLarge?.copyWith(
                                fontWeight: FontWeight.w800,
                              ),
                            ),
                          ),
                        ],
                      ),
                    ),
                  ],
                ),
              ),
            ),
          ),
          const SizedBox(height: WoTokens.space5),
          for (var i = 0; i < breakdown.length; i++) ...[
            _AnnualCategoryRow(
              item: breakdown[i],
              color: accountingCategoryColor(breakdown[i].category.code),
            ),
            if (i != breakdown.length - 1)
              const SizedBox(height: WoTokens.space3),
          ],
        ],
      ),
    );
  }
}

class _AnnualCategoryRow extends StatelessWidget {
  const _AnnualCategoryRow({required this.item, required this.color});

  final CategoryExpenseBreakdown item;
  final Color color;

  @override
  Widget build(BuildContext context) {
    final wo = context.wo;
    final t = Theme.of(context).textTheme;
    return Semantics(
      label:
          '${item.category.label}，${formatAnnualMoney(item.amount)}，${_percent(item.fraction)}，${item.count}笔',
      child: Row(
        children: [
          Container(
            width: 12,
            height: 12,
            decoration: BoxDecoration(color: color, shape: BoxShape.circle),
          ),
          const SizedBox(width: WoTokens.space2),
          Text(item.category.emoji, style: const TextStyle(fontSize: 16)),
          const SizedBox(width: WoTokens.space2),
          Expanded(
            child: Text(
              item.category.label,
              style: t.bodyMedium?.copyWith(fontWeight: FontWeight.w600),
            ),
          ),
          const SizedBox(width: WoTokens.space3),
          Column(
            crossAxisAlignment: CrossAxisAlignment.end,
            children: [
              Text(
                formatAnnualMoney(item.amount),
                style: t.bodyMedium?.copyWith(fontWeight: FontWeight.w700),
              ),
              const SizedBox(height: 2),
              Text(
                '${item.count}笔 · ${_percent(item.fraction)}',
                style: t.bodySmall?.copyWith(color: wo.fgMid),
              ),
            ],
          ),
        ],
      ),
    );
  }
}

class _AnnualPiePainter extends CustomPainter {
  const _AnnualPiePainter(this.items);

  final List<CategoryExpenseBreakdown> items;

  @override
  void paint(Canvas canvas, Size size) {
    final center = size.center(Offset.zero);
    final radius = math.min(size.width, size.height) / 2 - 20;
    final rect = Rect.fromCircle(center: center, radius: radius);
    var start = -math.pi / 2;
    for (final item in items) {
      final sweep = math.pi * 2 * item.fraction;
      canvas.drawArc(
        rect,
        start,
        sweep,
        false,
        Paint()
          ..color = accountingCategoryColor(item.category.code)
          ..style = PaintingStyle.stroke
          ..strokeWidth = 34
          ..strokeCap = StrokeCap.butt,
      );
      start += sweep;
    }
  }

  @override
  bool shouldRepaint(covariant _AnnualPiePainter oldDelegate) => true;
}

class _EmptyAnnualCard extends StatelessWidget {
  const _EmptyAnnualCard({required this.year});

  final int year;

  @override
  Widget build(BuildContext context) {
    final wo = context.wo;
    final t = Theme.of(context).textTheme;
    return WoCard(
      padding: const EdgeInsets.symmetric(
        horizontal: WoTokens.space5,
        vertical: WoTokens.space8,
      ),
      child: Center(
        child: Column(
          children: [
            const Icon(Icons.bar_chart_outlined, size: 42),
            const SizedBox(height: WoTokens.space3),
            Text('$year年暂无支出记录', style: t.titleMedium),
            const SizedBox(height: WoTokens.space1),
            Text(
              '这一年还没有记账记录，可点击上方切换其他年份查看。',
              style: t.bodyMedium?.copyWith(color: wo.fgMid),
              textAlign: TextAlign.center,
            ),
          ],
        ),
      ),
    );
  }
}
