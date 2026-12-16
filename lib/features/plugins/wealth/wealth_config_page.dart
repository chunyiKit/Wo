import 'package:flutter/material.dart';

import '../../../data/models.dart';
import '../../../data/wo_session.dart';
import '../../../theme/wo_tokens.dart';
import '../../../widgets/wo_card.dart';
import 'wealth_common.dart';

/// 资产配置比例、安全垫参数、再平衡与估值红绿灯阈值设置页。
/// 所有大类比例均可在 App 端自由增删调整，保存前实时校验合计 100%。
class WealthConfigPage extends StatefulWidget {
  const WealthConfigPage({super.key});

  @override
  State<WealthConfigPage> createState() => _WealthConfigPageState();
}

class _BucketRowController {
  _BucketRowController({
    required this.code,
    required String label,
    required String emoji,
    required double pct,
  })  : labelCtrl = TextEditingController(text: label),
        emojiCtrl = TextEditingController(text: emoji),
        pctCtrl = TextEditingController(
          text: pct == pct.roundToDouble()
              ? pct.toStringAsFixed(0)
              : pct.toStringAsFixed(1),
        );

  final String code;
  final TextEditingController labelCtrl;
  final TextEditingController emojiCtrl;
  final TextEditingController pctCtrl;

  double get pct => double.tryParse(pctCtrl.text.trim()) ?? 0;

  void dispose() {
    labelCtrl.dispose();
    emojiCtrl.dispose();
    pctCtrl.dispose();
  }
}

class _WealthConfigPageState extends State<WealthConfigPage> {
  final _emergencyCtrl = TextEditingController();
  final _monthsCtrl = TextEditingController();
  final _investRatioCtrl = TextEditingController();
  final _driftCtrl = TextEditingController();
  final _qdiiCtrl = TextEditingController();
  final _deepGreenCtrl = TextEditingController();
  final _lightGreenCtrl = TextEditingController();
  final _yellowCtrl = TextEditingController();
  final _orangeCtrl = TextEditingController();
  final _erpMinCtrl = TextEditingController();

  final List<_BucketRowController> _buckets = [];
  bool _loading = true;
  bool _submitting = false;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (mounted) _load();
    });
  }

  @override
  void dispose() {
    _emergencyCtrl.dispose();
    _monthsCtrl.dispose();
    _investRatioCtrl.dispose();
    _driftCtrl.dispose();
    _qdiiCtrl.dispose();
    _deepGreenCtrl.dispose();
    _lightGreenCtrl.dispose();
    _yellowCtrl.dispose();
    _orangeCtrl.dispose();
    _erpMinCtrl.dispose();
    for (final b in _buckets) {
      b.dispose();
    }
    super.dispose();
  }

  Future<void> _load() async {
    final session = WoScope.of(context);
    final fid = session.currentFamilyId;
    if (fid == null) {
      setState(() => _loading = false);
      return;
    }
    try {
      final cfg = await session.api.wealthConfig(fid);
      if (!mounted) return;
      for (final b in _buckets) {
        b.dispose();
      }
      _buckets.clear();
      for (final item in cfg.targetAllocations) {
        _buckets.add(
          _BucketRowController(
            code: item.code,
            label: item.label,
            emoji: item.emoji,
            pct: item.targetPct,
          ),
        );
      }
      _emergencyCtrl.text = cfg.emergencyFundTarget.toStringAsFixed(0);
      _monthsCtrl.text = '${cfg.livingExpenseMonths}';
      _investRatioCtrl.text = (cfg.monthlyInvestRatio * 100).toStringAsFixed(0);
      _driftCtrl.text = cfg.rebalanceDriftPct.toStringAsFixed(1);
      _qdiiCtrl.text = cfg.qdiiMaxPremiumPct.toStringAsFixed(1);
      _deepGreenCtrl.text = '${cfg.valuationThresholds.deepGreenMax}';
      _lightGreenCtrl.text = '${cfg.valuationThresholds.lightGreenMax}';
      _yellowCtrl.text = '${cfg.valuationThresholds.yellowMax}';
      _orangeCtrl.text = '${cfg.valuationThresholds.orangeMax}';
      _erpMinCtrl.text = '${cfg.valuationThresholds.erpHighMin}';
      setState(() => _loading = false);
    } catch (e) {
      if (mounted) {
        setState(() => _loading = false);
        showWealthToast(context, wealthErrorMessage(e));
      }
    }
  }

  double get _totalPct => _buckets.fold(0.0, (sum, b) => sum + b.pct);

  void _addCustomBucket() {
    final code = 'custom_${DateTime.now().millisecondsSinceEpoch % 10000}';
    setState(() {
      _buckets.add(
        _BucketRowController(
          code: code,
          label: '自定义资产',
          emoji: '✨',
          pct: 0,
        ),
      );
    });
  }

  void _removeBucket(int index) {
    if (_buckets.length <= 1) return;
    setState(() {
      _buckets[index].dispose();
      _buckets.removeAt(index);
    });
  }

  Future<void> _save() async {
    if (_submitting) return;
    if ((_totalPct - 100).abs() > 0.05) {
      showWealthToast(
        context,
        '核心大类目标比例之和必须等于 100%（当前 ${_totalPct.toStringAsFixed(1)}%）',
      );
      return;
    }
    final session = WoScope.of(context);
    final fid = session.currentFamilyId;
    if (fid == null) return;

    final targets = <WealthBucketTarget>[];
    for (final row in _buckets) {
      final label = row.labelCtrl.text.trim();
      if (label.isEmpty) {
        showWealthToast(context, '请填写所有资产大类的名称');
        return;
      }
      targets.add(
        WealthBucketTarget(
          code: row.code,
          label: label,
          emoji: row.emojiCtrl.text.trim().isEmpty
              ? '📦'
              : row.emojiCtrl.text.trim(),
          targetPct: row.pct,
        ),
      );
    }

    final investPct =
        (double.tryParse(_investRatioCtrl.text.trim()) ?? 100).clamp(0, 100);
    final thresholds = WealthValuationThresholds(
      deepGreenMax: int.tryParse(_deepGreenCtrl.text.trim()) ?? 20,
      lightGreenMax: int.tryParse(_lightGreenCtrl.text.trim()) ?? 40,
      yellowMax: int.tryParse(_yellowCtrl.text.trim()) ?? 70,
      orangeMax: int.tryParse(_orangeCtrl.text.trim()) ?? 80,
      erpHighMin: int.tryParse(_erpMinCtrl.text.trim()) ?? 80,
    );

    setState(() => _submitting = true);
    final nav = Navigator.of(context);
    try {
      await session.api.updateWealthConfig(
        fid,
        emergencyFundTarget:
            double.tryParse(_emergencyCtrl.text.trim()) ?? 200000,
        livingExpenseMonths: int.tryParse(_monthsCtrl.text.trim()) ?? 6,
        monthlyInvestRatio: investPct / 100.0,
        rebalanceDriftPct: double.tryParse(_driftCtrl.text.trim()) ?? 5.0,
        qdiiMaxPremiumPct: double.tryParse(_qdiiCtrl.text.trim()) ?? 2.5,
        targetAllocations: targets,
        valuationThresholds: thresholds,
      );
      if (mounted) nav.pop(true);
    } catch (e) {
      if (mounted) {
        setState(() => _submitting = false);
        showWealthToast(context, wealthErrorMessage(e));
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final wo = context.wo;
    final t = Theme.of(context).textTheme;
    final sumOk = (_totalPct - 100).abs() <= 0.05;

    return WoScaffold(
      backgroundColor: wo.bg,
      appBar: const WoAppBar(title: Text('配置比例与规则')),
      body: SafeArea(
        child: _loading
            ? const Center(child: WoProgressIndicator())
            : SingleChildScrollView(
                padding: const EdgeInsets.all(WoTokens.space4),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    WoCard(
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Row(
                            children: [
                              Text('核心资产目标比例', style: t.titleSmall),
                              const Spacer(),
                              Text(
                                '合计 ${_totalPct.toStringAsFixed(1)}%',
                                style: t.titleSmall?.copyWith(
                                  color: sumOk ? wealthGreen : wo.danger,
                                  fontWeight: FontWeight.w700,
                                ),
                              ),
                            ],
                          ),
                          const SizedBox(height: 4),
                          Text(
                            '所有比例均可自由修改或增删（旧仓过渡区与独立个股仓不占此处 100%）。',
                            style: t.labelSmall?.copyWith(color: wo.fgDim),
                          ),
                          const SizedBox(height: WoTokens.space3),
                          for (var i = 0; i < _buckets.length; i++) ...[
                            Row(
                              children: [
                                SizedBox(
                                  width: 44,
                                  child: WoTextField(
                                    controller: _buckets[i].emojiCtrl,
                                    textAlign: TextAlign.center,
                                    decoration: const InputDecoration(
                                      isDense: true,
                                    ),
                                  ),
                                ),
                                const SizedBox(width: 8),
                                Expanded(
                                  child: WoTextField(
                                    controller: _buckets[i].labelCtrl,
                                    decoration: const InputDecoration(
                                      isDense: true,
                                      labelText: '大类名称',
                                    ),
                                  ),
                                ),
                                const SizedBox(width: 8),
                                SizedBox(
                                  width: 78,
                                  child: WoTextField(
                                    controller: _buckets[i].pctCtrl,
                                    keyboardType:
                                        const TextInputType.numberWithOptions(
                                      decimal: true,
                                    ),
                                    onChanged: (_) => setState(() {}),
                                    decoration: const InputDecoration(
                                      isDense: true,
                                      suffixText: '%',
                                    ),
                                  ),
                                ),
                                if (_buckets.length > 1)
                                  WoIconButton(
                                    tooltip: '移除',
                                    icon: Icon(
                                      Icons.close,
                                      size: 18,
                                      color: wo.fgDim,
                                    ),
                                    onPressed: () => _removeBucket(i),
                                  ),
                              ],
                            ),
                            const SizedBox(height: WoTokens.space2),
                          ],
                          Align(
                            alignment: Alignment.centerLeft,
                            child: WoOutlinedButton.icon(
                              onPressed: _addCustomBucket,
                              icon: const Icon(Icons.add, size: 18),
                              label: const Text('新增大类（如留 5% 恒生科技）'),
                            ),
                          ),
                        ],
                      ),
                    ),
                    const SizedBox(height: WoTokens.space3),
                    WoCard(
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Text('安全垫与再平衡纪律', style: t.titleSmall),
                          const SizedBox(height: WoTokens.space3),
                          WoTextField(
                            controller: _emergencyCtrl,
                            keyboardType: const TextInputType.numberWithOptions(
                              decimal: true,
                            ),
                            decoration: const InputDecoration(
                              labelText: '固定应急资金目标',
                              prefixText: '¥ ',
                            ),
                          ),
                          const SizedBox(height: WoTokens.space2),
                          Row(
                            children: [
                              Expanded(
                                child: WoTextField(
                                  controller: _monthsCtrl,
                                  keyboardType: TextInputType.number,
                                  decoration: const InputDecoration(
                                    labelText: '生活费预留月数',
                                    suffixText: '个月',
                                  ),
                                ),
                              ),
                              const SizedBox(width: 12),
                              Expanded(
                                child: WoTextField(
                                  controller: _investRatioCtrl,
                                  keyboardType: TextInputType.number,
                                  decoration: const InputDecoration(
                                    labelText: '月结余投入比例',
                                    suffixText: '%',
                                  ),
                                ),
                              ),
                            ],
                          ),
                          const SizedBox(height: WoTokens.space2),
                          Row(
                            children: [
                              Expanded(
                                child: WoTextField(
                                  controller: _driftCtrl,
                                  keyboardType:
                                      const TextInputType.numberWithOptions(
                                    decimal: true,
                                  ),
                                  decoration: const InputDecoration(
                                    labelText: '再平衡偏离阈值',
                                    suffixText: '%',
                                  ),
                                ),
                              ),
                              const SizedBox(width: 12),
                              Expanded(
                                child: WoTextField(
                                  controller: _qdiiCtrl,
                                  keyboardType:
                                      const TextInputType.numberWithOptions(
                                    decimal: true,
                                  ),
                                  decoration: const InputDecoration(
                                    labelText: 'QDII 溢价红线',
                                    suffixText: '%',
                                  ),
                                ),
                              ),
                            ],
                          ),
                        ],
                      ),
                    ),
                    const SizedBox(height: WoTokens.space3),
                    WoCard(
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Text('五档估值分位阈值（近 10 年 %）', style: t.titleSmall),
                          const SizedBox(height: WoTokens.space3),
                          Row(
                            children: [
                              Expanded(
                                child: WoTextField(
                                  controller: _deepGreenCtrl,
                                  keyboardType: TextInputType.number,
                                  decoration: const InputDecoration(
                                    labelText: '深绿上限',
                                    suffixText: '%',
                                  ),
                                ),
                              ),
                              const SizedBox(width: 10),
                              Expanded(
                                child: WoTextField(
                                  controller: _lightGreenCtrl,
                                  keyboardType: TextInputType.number,
                                  decoration: const InputDecoration(
                                    labelText: '浅绿上限',
                                    suffixText: '%',
                                  ),
                                ),
                              ),
                            ],
                          ),
                          const SizedBox(height: WoTokens.space2),
                          Row(
                            children: [
                              Expanded(
                                child: WoTextField(
                                  controller: _yellowCtrl,
                                  keyboardType: TextInputType.number,
                                  decoration: const InputDecoration(
                                    labelText: '合理区上限',
                                    suffixText: '%',
                                  ),
                                ),
                              ),
                              const SizedBox(width: 10),
                              Expanded(
                                child: WoTextField(
                                  controller: _orangeCtrl,
                                  keyboardType: TextInputType.number,
                                  decoration: const InputDecoration(
                                    labelText: '偏高上限(超则红灯)',
                                    suffixText: '%',
                                  ),
                                ),
                              ),
                            ],
                          ),
                          const SizedBox(height: WoTokens.space2),
                          WoTextField(
                            controller: _erpMinCtrl,
                            keyboardType: TextInputType.number,
                            decoration: const InputDecoration(
                              labelText: '深绿确认所需 ERP 分位下限',
                              suffixText: '%',
                            ),
                          ),
                        ],
                      ),
                    ),
                    const SizedBox(height: WoTokens.space5),
                    WoFilledButton(
                      onPressed: (sumOk && !_submitting) ? _save : null,
                      child: _submitting
                          ? const SizedBox(
                              width: 18,
                              height: 18,
                              child: WoProgressIndicator(strokeWidth: 2),
                            )
                          : const Text('保存配置'),
                    ),
                    const SizedBox(height: WoTokens.space6),
                  ],
                ),
              ),
      ),
    );
  }
}
