import 'package:flutter/material.dart';

import '../../../data/models.dart';
import '../../../data/wo_session.dart';
import '../../../theme/wo_tokens.dart';
import '../../../widgets/async_view.dart';
import '../../../widgets/wo_card.dart';
import 'wealth_common.dart';

/// 「估值信号」Tab：展示核心宽基与旧仓观察清单的行情、10年估值分位、ERP 股债性价比、
/// 250 日均线乖离、QDII 溢价红线及五档红绿灯定投倍率。
class WealthSignalsView extends StatefulWidget {
  const WealthSignalsView({
    super.key,
    required this.refreshSignal,
    required this.onChanged,
  });

  final Listenable refreshSignal;
  final VoidCallback onChanged;

  @override
  State<WealthSignalsView> createState() => _WealthSignalsViewState();
}

class _WealthSignalsViewState extends State<WealthSignalsView> {
  late Future<List<WealthWatchItem>> _future;
  List<WealthWatchItem>? _items;
  bool _loaded = false;
  bool _syncing = false;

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

  Future<List<WealthWatchItem>> _fetch() {
    final session = WoScope.of(context);
    final fid = session.currentFamilyId;
    if (fid == null) return Future.value(const []);
    return session.api.wealthWatchlist(fid);
  }

  void _store(List<WealthWatchItem> list) {
    if (mounted) setState(() => _items = list);
  }

  Future<void> _retry() {
    setState(() {
      _items = null;
      _future = _fetch()..then(_store);
    });
    return _future;
  }

  Future<void> _refreshSilently() async {
    try {
      final list = await _fetch();
      if (mounted) setState(() => _items = list);
    } catch (_) {
      // 拉取失败保留旧数据。
    }
  }

  Future<void> _syncMarketNow() async {
    if (_syncing) return;
    final session = WoScope.of(context);
    final fid = session.currentFamilyId;
    if (fid == null) return;
    setState(() => _syncing = true);
    try {
      final refreshed = await session.api.refreshWealthWatchlist(fid);
      if (mounted) {
        setState(() {
          _items = refreshed;
          _syncing = false;
        });
        widget.onChanged();
        showWealthToast(context, '已刷新最新行情、年线乖离与 QDII 溢价率');
      }
    } catch (e) {
      if (mounted) {
        setState(() => _syncing = false);
        showWealthToast(context, wealthErrorMessage(e));
      }
    }
  }

  Future<void> _editMetrics(WealthWatchItem item) async {
    final peCtrl = TextEditingController(text: item.pe?.toStringAsFixed(2) ?? '');
    final pePctCtrl = TextEditingController(
      text: item.pePercentile10y?.toStringAsFixed(1) ?? '',
    );
    final pbPctCtrl = TextEditingController(
      text: item.pbPercentile10y?.toStringAsFixed(1) ?? '',
    );
    final erpPctCtrl = TextEditingController(
      text: item.erpPercentile10y?.toStringAsFixed(1) ?? '',
    );
    final divCtrl = TextEditingController(
      text: item.dividendYield?.toStringAsFixed(2) ?? '',
    );
    final qdiiCtrl = TextEditingController(
      text: item.qdiiPremiumPct?.toStringAsFixed(2) ?? '',
    );

    final confirmed = await showWoDialog<bool>(
      context: context,
      builder: (ctx) => WoAlertDialog(
        title: Text('更新「${item.name}」估值'),
        content: SingleChildScrollView(
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              WoTextField(
                controller: peCtrl,
                keyboardType:
                    const TextInputType.numberWithOptions(decimal: true),
                decoration: const InputDecoration(labelText: '当前 PE'),
              ),
              const SizedBox(height: 8),
              WoTextField(
                controller: pePctCtrl,
                keyboardType:
                    const TextInputType.numberWithOptions(decimal: true),
                decoration: const InputDecoration(
                  labelText: 'PE 近 10 年历史分位',
                  suffixText: '%',
                ),
              ),
              const SizedBox(height: 8),
              WoTextField(
                controller: pbPctCtrl,
                keyboardType:
                    const TextInputType.numberWithOptions(decimal: true),
                decoration: const InputDecoration(
                  labelText: 'PB 近 10 年历史分位',
                  suffixText: '%',
                ),
              ),
              const SizedBox(height: 8),
              WoTextField(
                controller: erpPctCtrl,
                keyboardType:
                    const TextInputType.numberWithOptions(decimal: true),
                decoration: const InputDecoration(
                  labelText: '股债性价比 ERP 10 年分位',
                  suffixText: '%',
                ),
              ),
              const SizedBox(height: 8),
              WoTextField(
                controller: divCtrl,
                keyboardType:
                    const TextInputType.numberWithOptions(decimal: true),
                decoration: const InputDecoration(
                  labelText: '股息率（红利/宽基）',
                  suffixText: '%',
                ),
              ),
              if (item.valuationKind == 'qdii_index') ...[
                const SizedBox(height: 8),
                WoTextField(
                  controller: qdiiCtrl,
                  keyboardType: const TextInputType.numberWithOptions(
                    decimal: true,
                    signed: true,
                  ),
                  decoration: const InputDecoration(
                    labelText: 'QDII 场内溢价率',
                    suffixText: '%',
                  ),
                ),
              ],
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
            child: const Text('保存并重算信号'),
          ),
        ],
      ),
    );

    final pe = double.tryParse(peCtrl.text.trim());
    final pePct = double.tryParse(pePctCtrl.text.trim());
    final pbPct = double.tryParse(pbPctCtrl.text.trim());
    final erpPct = double.tryParse(erpPctCtrl.text.trim());
    final div = double.tryParse(divCtrl.text.trim());
    final qdii = double.tryParse(qdiiCtrl.text.trim());
    peCtrl.dispose();
    pePctCtrl.dispose();
    pbPctCtrl.dispose();
    erpPctCtrl.dispose();
    divCtrl.dispose();
    qdiiCtrl.dispose();

    if (confirmed != true || !mounted) return;
    final session = WoScope.of(context);
    final fid = session.currentFamilyId;
    if (fid == null) return;
    try {
      await session.api.updateWealthWatchItem(
        fid,
        item.id,
        pe: pe,
        pePercentile10y: pePct,
        pbPercentile10y: pbPct,
        erpPercentile10y: erpPct,
        dividendYield: div,
        qdiiPremiumPct: qdii,
      );
      await _refreshSilently();
      widget.onChanged();
    } catch (e) {
      if (mounted) showWealthToast(context, wealthErrorMessage(e));
    }
  }

  Future<void> _addWatchItem() async {
    final codeCtrl = TextEditingController();
    final nameCtrl = TextEditingController();
    var kind = 'cn_index';
    var bucket = 'cn_broad';

    final confirmed = await showWoDialog<bool>(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setLocal) => WoAlertDialog(
          title: const Text('添加观察标的'),
          content: SingleChildScrollView(
            child: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                WoTextField(
                  controller: codeCtrl,
                  decoration: const InputDecoration(
                    labelText: 'ETF 代码',
                    hintText: '如 510300 / 159941',
                  ),
                ),
                const SizedBox(height: 8),
                WoTextField(
                  controller: nameCtrl,
                  decoration: const InputDecoration(
                    labelText: '标的名称',
                    hintText: '如 沪深300ETF',
                  ),
                ),
                const SizedBox(height: 10),
                Wrap(
                  spacing: 6,
                  runSpacing: 4,
                  children: [
                    for (final k in valuationKinds)
                      WoChoiceChip(
                        label: Text(valuationKindLabel(k)),
                        selected: kind == k,
                        onSelected: (_) => setLocal(() {
                          kind = k;
                          bucket = switch (k) {
                            'cn_index' => 'cn_broad',
                            'dividend_index' => 'dividend_fcf',
                            'qdii_index' => 'overseas_broad',
                            'gold' => 'gold',
                            _ => legacyExitBucket,
                          };
                        }),
                      ),
                  ],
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
              child: const Text('添加'),
            ),
          ],
        ),
      ),
    );
    final code = codeCtrl.text.trim();
    final name = nameCtrl.text.trim();
    codeCtrl.dispose();
    nameCtrl.dispose();

    if (confirmed != true || code.isEmpty || name.isEmpty || !mounted) return;
    final session = WoScope.of(context);
    final fid = session.currentFamilyId;
    if (fid == null) return;
    try {
      await session.api.createWealthWatchItem(
        fid,
        code: code,
        name: name,
        bucket: bucket,
        valuationKind: kind,
      );
      await _refreshSilently();
      widget.onChanged();
    } catch (e) {
      if (mounted) showWealthToast(context, wealthErrorMessage(e));
    }
  }

  Future<void> _deleteWatchItem(WealthWatchItem item) async {
    final confirmed = await showWoDialog<bool>(
      context: context,
      builder: (ctx) => WoAlertDialog(
        title: const Text('移除观察标的'),
        content: Text('确定从观察清单移除「${item.name}」吗？'),
        actions: [
          WoTextButton(
            onPressed: () => Navigator.of(ctx).pop(false),
            child: const Text('取消'),
          ),
          WoTextButton(
            onPressed: () => Navigator.of(ctx).pop(true),
            child: const Text('移除'),
          ),
        ],
      ),
    );
    if (confirmed != true || !mounted) return;
    final session = WoScope.of(context);
    final fid = session.currentFamilyId;
    if (fid == null) return;
    try {
      await session.api.deleteWealthWatchItem(fid, item.id);
      await _refreshSilently();
      widget.onChanged();
    } catch (e) {
      if (mounted) showWealthToast(context, wealthErrorMessage(e));
    }
  }

  @override
  Widget build(BuildContext context) {
    final cached = _items;
    return cached != null
        ? _content(context, cached)
        : AsyncView<List<WealthWatchItem>>(
            future: _future,
            onRetry: _retry,
            builder: _content,
          );
  }

  Widget _content(BuildContext context, List<WealthWatchItem> items) {
    final wo = context.wo;
    final t = Theme.of(context).textTheme;
    return RefreshIndicator(
      onRefresh: _syncMarketNow,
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
              Expanded(
                child: WoFilledButton.icon(
                  onPressed: _syncing ? null : _syncMarketNow,
                  icon: _syncing
                      ? const SizedBox(
                          width: 16,
                          height: 16,
                          child: WoProgressIndicator(strokeWidth: 2),
                        )
                      : const Icon(Icons.sync, size: 18),
                  label: Text(_syncing ? '正在同步行情…' : '刷新行情与溢价'),
                ),
              ),
              const SizedBox(width: WoTokens.space2),
              WoOutlinedButton.icon(
                onPressed: _addWatchItem,
                icon: const Icon(Icons.add, size: 18),
                label: const Text('加标的'),
              ),
            ],
          ),
          const SizedBox(height: 6),
          Text(
            '点击卡片可手工补充 10 年 PE/PB/ERP 分位（也可由 Mac 端 Antigravity 自动推送）；长按可移除。',
            style: t.labelSmall?.copyWith(color: wo.fgDim),
          ),
          const SizedBox(height: WoTokens.space3),
          for (final item in items) ...[
            _WatchCard(
              item: item,
              onTap: () => _editMetrics(item),
              onLongPress: () => _deleteWatchItem(item),
            ),
            const SizedBox(height: WoTokens.space2),
          ],
        ],
      ),
    );
  }
}

class _WatchCard extends StatelessWidget {
  const _WatchCard({
    required this.item,
    required this.onTap,
    required this.onLongPress,
  });

  final WealthWatchItem item;
  final VoidCallback onTap;
  final VoidCallback onLongPress;

  @override
  Widget build(BuildContext context) {
    final wo = context.wo;
    final t = Theme.of(context).textTheme;
    final metrics = <String>[
      if (item.pe != null) 'PE ${item.pe!.toStringAsFixed(1)}',
      if (item.pePercentile10y != null)
        'PE分位 ${item.pePercentile10y!.toStringAsFixed(0)}%',
      if (item.pbPercentile10y != null)
        'PB分位 ${item.pbPercentile10y!.toStringAsFixed(0)}%',
      if (item.erpPct != null) 'ERP ${item.erpPct!.toStringAsFixed(2)}%',
      if (item.dividendYield != null)
        '股息 ${item.dividendYield!.toStringAsFixed(2)}%',
      if (item.ma250DeviationPct != null)
        '年线乖离 ${formatPct(item.ma250DeviationPct!, sign: true)}',
      if (item.qdiiPremiumPct != null)
        '溢价率 ${formatPct(item.qdiiPremiumPct!, sign: true)}',
    ];

    return WoCard(
      onTap: onTap,
      onLongPress: onLongPress,
      padding: const EdgeInsets.all(WoTokens.space3),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Row(
                      children: [
                        Text(
                          item.name,
                          style: t.titleSmall?.copyWith(
                            fontWeight: FontWeight.w700,
                          ),
                        ),
                        const SizedBox(width: 6),
                        Text(
                          item.code,
                          style: t.labelSmall?.copyWith(color: wo.fgDim),
                        ),
                      ],
                    ),
                    const SizedBox(height: 2),
                    Text(
                      '${valuationKindLabel(item.valuationKind)} · 定投倍率 ${item.dcaMultiplier.toStringAsFixed(1)}x',
                      style: t.labelSmall?.copyWith(color: wo.fgMid),
                    ),
                  ],
                ),
              ),
              Column(
                crossAxisAlignment: CrossAxisAlignment.end,
                children: [
                  signalBadge(context, item.signalLevel, compact: true),
                  if (item.latestPrice != null) ...[
                    const SizedBox(height: 4),
                    Text(
                      '${item.latestPrice!.toStringAsFixed(3)}'
                      '${item.changePct != null ? ' (${formatPct(item.changePct!, sign: true)})' : ''}',
                      style: t.labelSmall?.copyWith(
                        color: item.changePct != null
                            ? pnlColor(item.changePct!, wo)
                            : wo.fgMid,
                        fontWeight: FontWeight.w600,
                      ),
                    ),
                  ],
                ],
              ),
            ],
          ),
          if (metrics.isNotEmpty) ...[
            const SizedBox(height: 8),
            Wrap(
              spacing: 6,
              runSpacing: 4,
              children: [
                for (final m in metrics)
                  Container(
                    padding: const EdgeInsets.symmetric(
                      horizontal: 7,
                      vertical: 2,
                    ),
                    decoration: BoxDecoration(
                      color: wo.bgTint,
                      borderRadius: BorderRadius.circular(6),
                    ),
                    child: Text(
                      m,
                      style: t.labelSmall?.copyWith(color: wo.fgMid),
                    ),
                  ),
              ],
            ),
          ],
          if (item.signalReason != null && item.signalReason!.isNotEmpty) ...[
            const SizedBox(height: 8),
            Text(
              item.signalReason!,
              style: t.bodySmall?.copyWith(color: wo.fgMid),
            ),
          ],
          const SizedBox(height: 4),
          Text(
            '同步：${formatDateTimeShort(item.lastSyncedAt)}',
            style: t.labelSmall?.copyWith(color: wo.fgDim),
          ),
        ],
      ),
    );
  }
}
