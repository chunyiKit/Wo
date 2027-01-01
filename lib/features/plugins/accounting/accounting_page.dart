import '../../../widgets/wo_cinema.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:image_picker/image_picker.dart';

import '../../../data/api_client.dart';
import '../../../data/image_pick.dart';
import '../../../data/models.dart';
import '../../../data/wo_session.dart';
import '../../../theme/wo_tokens.dart';
import '../../../widgets/async_view.dart';
import '../../../widgets/member_avatar.dart';
import '../../../widgets/wo_card.dart';
import 'accounting_analysis_view.dart';
import 'accounting_annual_view.dart';
import 'accounting_entry_sheet.dart';
import 'expense_categories.dart';

typedef _AccountingData = ({
  AccountingSummary summary,
  List<Expense> expenses,
  List<ExpenseCategory> categories
});

enum _AccountingView { details, analysis, annual }

/// 记账主页：本月支出 / 预算概览 + 支出时间线（倒序）。
class AccountingPage extends StatefulWidget {
  const AccountingPage({super.key});

  @override
  State<AccountingPage> createState() => _AccountingPageState();
}

class _AccountingPageState extends State<AccountingPage> {
  // `_future` 只驱动首屏 spinner;数据缓存进 `_data`,之后的增删改 / 切月静默
  // 就地替换,不闪——见 CLAUDE.md「列表页刷新不能闪一下」。
  late Future<_AccountingData> _future;
  _AccountingData? _data;

  bool _loaded = false;

  // 当前查看的月份，默认进入时为本月；年度视角独立维护当前查看年份。
  late ({int year, int month}) _selected;
  late int _selectedYear;
  _AccountingView _view = _AccountingView.details;

  // 年度总结按需拉取（切到「年度」时首次加载），之后切年或增删改静默就地刷新。
  Future<AccountingAnnualSummary>? _annualFuture;
  AccountingAnnualSummary? _annualData;
  bool _annualRequested = false;
  int _annualReqSeq = 0;

  @override
  void initState() {
    super.initState();
    final now = DateTime.now();
    _selected = (year: now.year, month: now.month);
    _selectedYear = now.year;
  }

  bool get _isCurrentMonth {
    final now = DateTime.now();
    return _selected.year == now.year && _selected.month == now.month;
  }

  // 首次加载放在 didChangeDependencies 而非 initState：_fetch 通过
  // WoScope.of(context) 依赖 InheritedWidget，在 initState 阶段访问会抛异常。
  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    if (!_loaded) {
      _loaded = true;
      _future = _fetch()..then(_store);
    }
  }

  Future<_AccountingData> _fetch() {
    final session = WoScope.of(context);
    final familyId = session.currentFamilyId;
    return familyId == null
        ? Future.value(
            (
              summary: const AccountingSummary(monthTotal: 0),
              expenses: const <Expense>[],
              categories: expenseCategories,
            ),
          )
        : _load(session, familyId);
  }

  Future<_AccountingData> _load(WoSession session, String familyId) async {
    final summary = await session.api.accountingSummary(
      familyId,
      year: _selected.year,
      month: _selected.month,
    );
    final expenses = await session.api.expenses(
      familyId,
      year: _selected.year,
      month: _selected.month,
    );
    final categories = await session.api.accountingCategories(familyId);
    return (summary: summary, expenses: expenses, categories: categories);
  }

  void _store(_AccountingData data) {
    if (mounted) setState(() => _data = data);
  }

  Future<void> _retry() {
    setState(() {
      _data = null;
      _future = _fetch()..then(_store);
    });
    return _future;
  }

  void _selectMonth(({int year, int month}) m) {
    if (m == _selected) return;
    // 切月:立即高亮新月份,数据静默拉取后就地替换(不闪、不回到 spinner)。
    setState(() => _selected = m);
    _refreshSilently();
  }

  Future<AccountingAnnualSummary> _fetchAnnual(int year) {
    final session = WoScope.of(context);
    final familyId = session.currentFamilyId;
    if (familyId == null) {
      return Future.value(AccountingAnnualSummary(year: year));
    }
    return session.api.accountingAnnualSummary(familyId, year: year);
  }

  Future<AccountingAnnualSummary> _startAnnualLoad() {
    final seq = ++_annualReqSeq;
    final year = _selectedYear;
    return _fetchAnnual(year)
      ..then((summary) {
        if (mounted && seq == _annualReqSeq) {
          setState(() => _annualData = summary);
        }
      });
  }

  Future<void> _retryAnnual() {
    final f = _startAnnualLoad();
    setState(() {
      _annualData = null;
      _annualRequested = true;
      _annualFuture = f;
    });
    return f;
  }

  Future<void> _refreshAnnualSilently() async {
    final seq = ++_annualReqSeq;
    final year = _selectedYear;
    try {
      final summary = await _fetchAnnual(year);
      if (mounted && seq == _annualReqSeq) {
        setState(() => _annualData = summary);
      }
    } catch (_) {
      // 拉取失败保留旧数据，不闪屏。
    }
  }

  void _switchView(_AccountingView next) {
    if (next == _view) return;
    setState(() => _view = next);
    if (next == _AccountingView.annual) {
      if (!_annualRequested) {
        _annualRequested = true;
        _annualFuture = _startAnnualLoad();
      } else {
        _refreshAnnualSilently();
      }
    }
  }

  void _selectYear(int year) {
    if (year == _selectedYear) return;
    setState(() => _selectedYear = year);
    if (!_annualRequested) {
      _annualRequested = true;
      _annualFuture = _startAnnualLoad();
    } else {
      _refreshAnnualSilently();
    }
  }

  void _jumpToMonth(int year, int month) {
    final target = (year: year, month: month);
    setState(() {
      _selected = target;
      _view = _AccountingView.details;
    });
    _refreshSilently();
  }

  Future<void> _refreshSilently() async {
    try {
      final data = await _fetch();
      if (mounted) setState(() => _data = data);
    } catch (_) {
      // 拉取失败就继续显示旧数据,不打断操作。
    }
    if (_annualRequested && mounted) {
      await _refreshAnnualSilently();
    }
    if (mounted) await WoScope.of(context).refresh();
  }

  Future<void> _addExpense() async {
    await _openEntry();
  }

  bool _openingEntry = false;

  Future<void> _openEntry({Expense? existing, ReceiptDraft? draft}) async {
    if (_openingEntry) return;
    final session = WoScope.of(context);
    final familyId = session.currentFamilyId;
    if (familyId == null) return;
    _openingEntry = true;
    try {
      final categories = await session.api.accountingCategories(familyId);
      if (!mounted) return;
      await showExpenseEntrySheet(
        context,
        categories: categories,
        existing: existing,
        draft: draft,
      );
      // 新增分类后即使取消记账，分类也已保存；静默同步到主页。
      if (mounted) await _refreshSilently();
    } catch (error) {
      if (mounted) _toast(error);
    } finally {
      _openingEntry = false;
    }
  }

  /// 拍小票：选图 → AI 识别一笔草稿 → 预填「记一笔」表单供确认。识别失败也照常
  /// 打开空白表单让用户手填，绝不卡住记账。
  Future<void> _scanReceipt() async {
    final source = await showWoModalBottomSheet<ImageSource>(
      context: context,
      builder: (ctx) => SafeArea(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            WoListTile(
              leading: const Icon(Icons.camera_alt_outlined),
              title: const Text('拍小票'),
              onTap: () => Navigator.of(ctx).pop(ImageSource.camera),
            ),
            WoListTile(
              leading: const Icon(Icons.photo_library_outlined),
              title: const Text('从相册选'),
              subtitle: const Text('小票、账单或支付截图都行'),
              onTap: () => Navigator.of(ctx).pop(ImageSource.gallery),
            ),
          ],
        ),
      ),
    );
    if (source == null || !mounted) return;

    final bytes = await pickAndCompressImage(source: source);
    if (bytes == null || !mounted) return;

    final session = WoScope.of(context);
    final familyId = session.currentFamilyId;
    if (familyId == null) return;

    final nav = Navigator.of(context);
    showWoDialog<void>(
      context: context,
      barrierDismissible: false,
      builder: (_) => const _ScanningDialog(),
    );

    ReceiptDraft? draft;
    Object? error;
    try {
      draft = await session.api.scanReceipt(familyId, bytes: bytes);
    } catch (e) {
      error = e;
    }
    if (!mounted) return;
    nav.pop(); // 关闭识别中弹窗
    if (error != null) _toast(error);

    // 识别成功就预填草稿；失败则 draft 为空，打开空白表单手填。
    await _openEntry(draft: draft);
  }

  Future<void> _editExpense(Expense e) async {
    await _openEntry(existing: e);
  }

  Future<void> _onLongPress(Expense e) async {
    final action = await showWoModalBottomSheet<String>(
      context: context,
      builder: (ctx) => SafeArea(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            WoListTile(
              leading: const Icon(Icons.edit_outlined),
              title: const Text('编辑'),
              onTap: () => Navigator.of(ctx).pop('edit'),
            ),
            WoListTile(
              leading: const Icon(Icons.delete_outline),
              title: const Text('删除'),
              onTap: () => Navigator.of(ctx).pop('delete'),
            ),
          ],
        ),
      ),
    );
    if (action == 'edit') {
      await _editExpense(e);
    } else if (action == 'delete') {
      await _deleteExpense(e);
    }
  }

  Future<void> _deleteExpense(Expense e) async {
    final confirmed = await showWoDialog<bool>(
      context: context,
      builder: (ctx) => WoAlertDialog(
        title: const Text('删除支出'),
        content: const Text('确定删除这笔支出吗？此操作不可撤销。'),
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
    final familyId = session.currentFamilyId;
    if (familyId == null) return;
    try {
      await session.api.deleteExpense(familyId, e.id);
      await _refreshSilently();
    } catch (err) {
      if (mounted) _toast(err);
    }
  }

  Future<void> _editBudget(double? current) async {
    final session = WoScope.of(context);
    final familyId = session.currentFamilyId;
    if (familyId == null) return;
    final controller = TextEditingController(
      text: current == null
          ? ''
          : (current == current.roundToDouble()
              ? current.toInt().toString()
              : current.toStringAsFixed(2)),
    );
    final saved = await showWoDialog<double>(
      context: context,
      builder: (ctx) => WoAlertDialog(
        title: const Text('设置每月预算'),
        content: WoTextField(
          controller: controller,
          autofocus: true,
          keyboardType: const TextInputType.numberWithOptions(decimal: true),
          inputFormatters: [
            FilteringTextInputFormatter.allow(RegExp(r'^\d*\.?\d{0,2}')),
          ],
          decoration: const InputDecoration(
            prefixText: '¥ ',
            hintText: '比如 5000',
          ),
        ),
        actions: [
          WoTextButton(
            onPressed: () => Navigator.of(ctx).pop(),
            child: const Text('取消'),
          ),
          WoTextButton(
            onPressed: () {
              final v = double.tryParse(controller.text.trim());
              if (v != null && v > 0) Navigator.of(ctx).pop(v);
            },
            child: const Text('保存'),
          ),
        ],
      ),
    );
    if (saved == null) return;
    try {
      await session.api.setBudget(familyId, saved);
      await _refreshSilently();
    } catch (err) {
      if (mounted) _toast(err);
    }
  }

  void _toast(Object error) {
    final msg = switch (error) {
      ApiException e => e.message,
      NetworkException e => e.message,
      _ => '操作失败',
    };
    ScaffoldMessenger.of(context).showSnackBar(WoSnackBar(content: Text(msg)));
  }

  @override
  Widget build(BuildContext context) {
    final wo = context.wo;
    return WoScaffold(
      backgroundColor: wo.bg,
      appBar: WoAppBar(
        title: const Text('记账'),
        actions: [
          WoIconButton(
            tooltip: '拍小票',
            icon: const Icon(Icons.document_scanner_outlined),
            onPressed: _scanReceipt,
          ),
        ],
      ),
      floatingActionButton: WoFloatingActionButton(
        onPressed: _addExpense,
        child: const Icon(Icons.add),
      ),
      body: SafeArea(
        child: _data != null
            ? _buildContent(context, _data!)
            : AsyncView<_AccountingData>(
                future: _future,
                onRetry: _retry,
                builder: _buildContent,
              ),
      ),
    );
  }

  Widget _buildContent(BuildContext context, _AccountingData data) {
    return ListView(
      padding: const EdgeInsets.fromLTRB(
        WoTokens.space4,
        WoTokens.space4,
        WoTokens.space4,
        100,
      ),
      children: [
        if (_view == _AccountingView.annual)
          _YearSelector(
            selectedYear: _selectedYear,
            availableYears: _annualData?.availableYears ?? const [],
            onSelect: _selectYear,
          )
        else
          _MonthSelector(selected: _selected, onSelect: _selectMonth),
        const SizedBox(height: WoTokens.space3),
        _AccountingViewSwitcher(
          selected: _view,
          onChanged: _switchView,
        ),
        const SizedBox(height: WoTokens.space4),
        if (_view == _AccountingView.details) ...[
          _SummaryCard(
            summary: data.summary,
            monthLabel: _selected.month,
            isCurrentMonth: _isCurrentMonth,
            onEditBudget: () => _editBudget(data.summary.budget),
          ),
          const SizedBox(height: WoTokens.space5),
          if (data.expenses.isEmpty)
            _EmptyExpenses(onAdd: _addExpense, isCurrentMonth: _isCurrentMonth)
          else
            for (var index = 0; index < data.expenses.length; index++) ...[
              _ExpenseTile(
                expense: data.expenses[index],
                categories: data.categories,
                onLongPress: () => _onLongPress(data.expenses[index]),
              ),
              if (index != data.expenses.length - 1)
                const SizedBox(height: WoTokens.space3),
            ],
        ] else if (_view == _AccountingView.analysis)
          AccountingAnalysisView(
            expenses: data.expenses,
            categories: data.categories,
            expenseBuilder: (expense) => _ExpenseTile(
              expense: expense,
              categories: data.categories,
              onLongPress: () => _onLongPress(expense),
            ),
          )
        else if (_annualData != null)
          AccountingAnnualView(
            summary: _annualData!,
            categories: data.categories,
            onEditBudget: () => _editBudget(
              _annualData!.monthlyBudget ?? data.summary.budget,
            ),
            onSelectMonth: _jumpToMonth,
          )
        else
          AsyncView<AccountingAnnualSummary>(
            future: _annualFuture ?? (_annualFuture = _startAnnualLoad()),
            onRetry: _retryAnnual,
            builder: (ctx, annual) => AccountingAnnualView(
              summary: annual,
              categories: data.categories,
              onEditBudget: () => _editBudget(
                annual.monthlyBudget ?? data.summary.budget,
              ),
              onSelectMonth: _jumpToMonth,
            ),
          ),
      ],
    );
  }
}

class _AccountingViewSwitcher extends StatelessWidget {
  const _AccountingViewSwitcher({
    required this.selected,
    required this.onChanged,
  });

  final _AccountingView selected;
  final ValueChanged<_AccountingView> onChanged;

  @override
  Widget build(BuildContext context) {
    return SegmentedButton<_AccountingView>(
      showSelectedIcon: false,
      segments: const [
        ButtonSegment(
          value: _AccountingView.details,
          icon: Icon(Icons.receipt_long_outlined, size: 18),
          label: Text('明细'),
        ),
        ButtonSegment(
          value: _AccountingView.analysis,
          icon: Icon(Icons.pie_chart_outline, size: 18),
          label: Text('分析'),
        ),
        ButtonSegment(
          value: _AccountingView.annual,
          icon: Icon(Icons.bar_chart_outlined, size: 18),
          label: Text('年度'),
        ),
      ],
      selected: {selected},
      onSelectionChanged: (values) => onChanged(values.first),
      expandedInsets: EdgeInsets.zero,
      style: const ButtonStyle(visualDensity: VisualDensity.compact),
    );
  }
}

String _money(double v) {
  if (v == v.roundToDouble()) return '¥${v.toInt()}';
  return '¥${v.toStringAsFixed(2)}';
}

class _SummaryCard extends StatelessWidget {
  const _SummaryCard({
    required this.summary,
    required this.monthLabel,
    required this.isCurrentMonth,
    required this.onEditBudget,
  });

  final AccountingSummary summary;
  final int monthLabel;
  final bool isCurrentMonth;
  final VoidCallback onEditBudget;

  @override
  Widget build(BuildContext context) {
    final wo = context.wo;
    final t = Theme.of(context).textTheme;
    final budget = summary.budget;
    final remaining = summary.remaining;

    Color? remainingColor;
    if (budget != null && budget > 0 && remaining != null) {
      final ratio = remaining / budget;
      if (ratio < 0.1) {
        remainingColor = wo.danger;
      } else if (ratio < 0.4) {
        remainingColor = wo.warning;
      }
    }

    return WoCard(
      color: wo.money,
      padding: const EdgeInsets.all(WoTokens.space6),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            isCurrentMonth ? '本月支出' : '$monthLabel月支出',
            style: t.labelMedium?.copyWith(color: wo.fgMid),
          ),
          const SizedBox(height: WoTokens.space1),
          Text(
            _money(summary.monthTotal),
            style: t.displaySmall?.copyWith(
              fontWeight: FontWeight.w400,
              fontSize: 38,
              letterSpacing: -1,
            ),
          ),
          const SizedBox(height: WoTokens.space2),
          // 本月支出拆分：预算内（计入预算扣除）+ 预算外（不计入）。小字展示。
          Wrap(
            spacing: WoTokens.space4,
            runSpacing: WoTokens.space1,
            children: [
              _SplitStat(label: '预算内', value: summary.budgetedTotal),
              _SplitStat(label: '预算外', value: summary.excludedTotal),
            ],
          ),
          const SizedBox(height: WoTokens.space4),
          Row(
            children: [
              Expanded(
                child: _StatItem(
                  label: '每月预算',
                  value: budget == null ? '未设置' : _money(budget),
                ),
              ),
              Expanded(
                child: _StatItem(
                  label: isCurrentMonth ? '本月剩余' : '$monthLabel月剩余',
                  value: remaining == null ? '—' : _money(remaining),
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

/// 本月支出旁的小字拆分项：「预算内 ¥X」/「预算外 ¥Y」。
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
          _money(value),
          style: t.labelMedium?.copyWith(fontWeight: FontWeight.w700),
        ),
      ],
    );
  }
}

class _StatItem extends StatelessWidget {
  const _StatItem({required this.label, required this.value, this.valueColor});

  final String label;
  final String value;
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
      ],
    );
  }
}

class _ExpenseTile extends StatelessWidget {
  const _ExpenseTile({
    required this.expense,
    required this.categories,
    required this.onLongPress,
  });

  final List<ExpenseCategory> categories;

  final Expense expense;
  final VoidCallback onLongPress;

  @override
  Widget build(BuildContext context) {
    final wo = context.wo;
    final t = Theme.of(context).textTheme;
    final cat = categoryFor(expense.category, categories);
    final who = expense.creatorName ?? '家人';
    final whoEmoji = expense.creatorEmoji ?? '👤';
    final created = expense.createdAt;
    final timeText = created == null ? '' : _timeLabel(created);
    // 记录人头像单独用真实头像展示，其余（名字 / 时间 / 备注）拼成一行小字。
    final subtitle = [
      who,
      if (timeText.isNotEmpty) timeText,
      if (expense.note != null && expense.note!.isNotEmpty) expense.note!,
    ].join(' · ');

    return WoCard(
      onLongPress: onLongPress,
      padding: const EdgeInsets.all(WoTokens.space4),
      child: Row(
        children: [
          Container(
            width: 44,
            height: 44,
            alignment: Alignment.center,
            decoration: BoxDecoration(
              color: wo.money,
              borderRadius: BorderRadius.circular(14),
            ),
            child: Text(cat.emoji, style: const TextStyle(fontSize: 22)),
          ),
          const SizedBox(width: WoTokens.space3),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  cat.label,
                  style: t.titleMedium?.copyWith(fontWeight: FontWeight.w600),
                ),
                const SizedBox(height: 3),
                Row(
                  children: [
                    MemberAvatar(
                      url: expense.creatorAvatarUrl,
                      emoji: whoEmoji,
                      size: 16,
                    ),
                    const SizedBox(width: 4),
                    Expanded(
                      child: Text(
                        subtitle,
                        style: t.bodySmall?.copyWith(color: wo.fgMid),
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                      ),
                    ),
                  ],
                ),
              ],
            ),
          ),
          const SizedBox(width: WoTokens.space3),
          Column(
            crossAxisAlignment: CrossAxisAlignment.end,
            children: [
              Text(
                _money(expense.amount),
                style: t.titleMedium?.copyWith(fontWeight: FontWeight.w700),
              ),
              if (expense.excludeFromBudget) ...[
                const SizedBox(height: 3),
                Container(
                  padding: const EdgeInsets.symmetric(
                    horizontal: 6,
                    vertical: 1,
                  ),
                  decoration: BoxDecoration(
                    color: wo.bgTint,
                    borderRadius: BorderRadius.circular(6),
                  ),
                  child: Text(
                    '预算外',
                    style: t.labelSmall?.copyWith(color: wo.fgMid),
                  ),
                ),
              ],
            ],
          ),
        ],
      ),
    );
  }

  static String _timeLabel(DateTime dt) {
    final now = DateTime.now();
    final isToday =
        dt.year == now.year && dt.month == now.month && dt.day == now.day;
    final hm =
        '${dt.hour.toString().padLeft(2, '0')}:${dt.minute.toString().padLeft(2, '0')}';
    if (isToday) return '今天 $hm';
    return '${dt.month}月${dt.day}日 $hm';
  }
}

/// 拍小票识别中的阻塞弹窗（单次结果、转圈合理——见 CLAUDE.md 约束的例外）。
class _ScanningDialog extends StatelessWidget {
  const _ScanningDialog();

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    return WoAlertDialog(
      content: Row(
        children: [
          const SizedBox(
            width: 22,
            height: 22,
            child: WoProgressIndicator(strokeWidth: 2),
          ),
          const SizedBox(width: WoTokens.space4),
          Text('正在识别小票…', style: t.bodyMedium),
        ],
      ),
    );
  }
}

class _EmptyExpenses extends StatelessWidget {
  const _EmptyExpenses({required this.onAdd, required this.isCurrentMonth});
  final VoidCallback onAdd;
  final bool isCurrentMonth;

  @override
  Widget build(BuildContext context) {
    final wo = context.wo;
    final t = Theme.of(context).textTheme;
    return Padding(
      padding: const EdgeInsets.only(top: WoTokens.space8),
      child: Column(
        children: [
          const WoEmptyMark(icon: Icons.account_balance_wallet_outlined),
          const SizedBox(height: WoTokens.space4),
          Text(isCurrentMonth ? '还没有支出记录' : '这个月没有支出记录', style: t.titleMedium),
          if (isCurrentMonth) ...[
            const SizedBox(height: WoTokens.space2),
            Text(
              '记下家里的第一笔开销吧。',
              style: t.bodyMedium?.copyWith(color: wo.fgMid),
              textAlign: TextAlign.center,
            ),
            const SizedBox(height: WoTokens.space5),
            WoFilledButton(onPressed: onAdd, child: const Text('记一笔')),
          ],
        ],
      ),
    );
  }
}

/// 月份筛选下拉：默认本月，可向前回看最近 12 个月。
class _MonthSelector extends StatelessWidget {
  const _MonthSelector({required this.selected, required this.onSelect});

  static const int _monthsBack = 12;

  final ({int year, int month}) selected;
  final ValueChanged<({int year, int month})> onSelect;

  List<({int year, int month})> _months() {
    final now = DateTime.now();
    // 本月在最前，向前回溯最近 12 个月；若从年度页跳转到更早月份，也并入下拉列表。
    final list = <({int year, int month})>[
      for (var i = 0; i < _monthsBack; i++)
        (
          year: DateTime(now.year, now.month - i, 1).year,
          month: DateTime(now.year, now.month - i, 1).month,
        ),
    ];
    if (!list.contains(selected)) {
      list.add(selected);
      list.sort((a, b) {
        final y = b.year.compareTo(a.year);
        return y != 0 ? y : b.month.compareTo(a.month);
      });
    }
    return list;
  }

  String _label(({int year, int month}) m) => '${m.year}年${m.month}月';

  @override
  Widget build(BuildContext context) {
    final wo = context.wo;
    final t = Theme.of(context).textTheme;
    return Align(
      alignment: Alignment.centerLeft,
      child: Container(
        padding: const EdgeInsets.symmetric(horizontal: WoTokens.space3),
        decoration: BoxDecoration(
          color: wo.bgElev,
          borderRadius: BorderRadius.circular(12),
          border: Border.all(color: wo.hairline),
        ),
        child: DropdownButtonHideUnderline(
          child: WoDropdownButton<({int year, int month})>(
            value: selected,
            isDense: true,
            borderRadius: BorderRadius.circular(12),
            icon: Icon(Icons.keyboard_arrow_down, color: wo.fgMid),
            style: t.titleSmall?.copyWith(
              color: wo.fg,
              fontWeight: FontWeight.w600,
            ),
            items: [
              for (final m in _months())
                DropdownMenuItem(value: m, child: Text(_label(m))),
            ],
            onChanged: (m) {
              if (m != null) onSelect(m);
            },
          ),
        ),
      ),
    );
  }
}

/// 年份筛选器：支持下拉选择有记录年份，也支持左右箭头快速切换上一年 / 下一年。
class _YearSelector extends StatelessWidget {
  const _YearSelector({
    required this.selectedYear,
    required this.availableYears,
    required this.onSelect,
  });

  final int selectedYear;
  final List<int> availableYears;
  final ValueChanged<int> onSelect;

  @override
  Widget build(BuildContext context) {
    final wo = context.wo;
    final t = Theme.of(context).textTheme;
    final nowYear = DateTime.now().year;
    final years = <int>{...availableYears, nowYear, selectedYear}.toList()
      ..sort((a, b) => b.compareTo(a));
    final maxYear = years.first;
    final canPrev = selectedYear > 1970;
    final canNext = selectedYear < maxYear;

    return Row(
      mainAxisSize: MainAxisSize.min,
      children: [
        Container(
          decoration: BoxDecoration(
            color: wo.bgElev,
            borderRadius: BorderRadius.circular(12),
            border: Border.all(color: wo.hairline),
          ),
          child: Row(
            mainAxisSize: MainAxisSize.min,
            children: [
              WoIconButton(
                key: const ValueKey('annual-year-prev'),
                tooltip: '上一年',
                visualDensity: VisualDensity.compact,
                iconSize: 20,
                color: wo.fgMid,
                disabledColor: wo.fgDim.withValues(alpha: 0.4),
                onPressed: canPrev ? () => onSelect(selectedYear - 1) : null,
                icon: const Icon(Icons.chevron_left),
              ),
              DropdownButtonHideUnderline(
                child: WoDropdownButton<int>(
                  key: const ValueKey('annual-year-dropdown'),
                  value: selectedYear,
                  isDense: true,
                  borderRadius: BorderRadius.circular(12),
                  icon: Icon(Icons.keyboard_arrow_down, color: wo.fgMid),
                  style: t.titleSmall?.copyWith(
                    color: wo.fg,
                    fontWeight: FontWeight.w600,
                  ),
                  items: [
                    for (final y in years)
                      DropdownMenuItem(value: y, child: Text('$y年')),
                  ],
                  onChanged: (y) {
                    if (y != null) onSelect(y);
                  },
                ),
              ),
              WoIconButton(
                key: const ValueKey('annual-year-next'),
                tooltip: '下一年',
                visualDensity: VisualDensity.compact,
                iconSize: 20,
                color: wo.fgMid,
                disabledColor: wo.fgDim.withValues(alpha: 0.4),
                onPressed: canNext ? () => onSelect(selectedYear + 1) : null,
                icon: const Icon(Icons.chevron_right),
              ),
            ],
          ),
        ),
      ],
    );
  }
}
