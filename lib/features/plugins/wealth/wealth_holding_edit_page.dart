import 'package:flutter/material.dart';

import '../../../data/models.dart';
import '../../../data/wo_session.dart';
import '../../../theme/wo_tokens.dart';
import 'wealth_common.dart';

/// 单条持仓新建 / 编辑页。保存成功后 `Navigator.pop(true)`。
class WealthHoldingEditPage extends StatefulWidget {
  const WealthHoldingEditPage({
    super.key,
    required this.config,
    this.existing,
  });

  final WealthConfig config;
  final WealthHolding? existing;

  @override
  State<WealthHoldingEditPage> createState() => _WealthHoldingEditPageState();
}

class _WealthHoldingEditPageState extends State<WealthHoldingEditPage> {
  late final TextEditingController _name;
  late final TextEditingController _code;
  late final TextEditingController _owner;
  late final TextEditingController _marketValue;
  late final TextEditingController _pnl;
  late final TextEditingController _shares;
  late final TextEditingController _unitCost;
  late final TextEditingController _currentPrice;
  late final TextEditingController _takeProfitPct;
  late final TextEditingController _stopLossPct;
  late final TextEditingController _fundamentalNote;
  late final TextEditingController _exitNote;

  late String _channel;
  late String _shareClass;
  late String _bucket;
  late String _fundamentalStatus;
  late bool _autoDca;
  bool _submitting = false;

  bool get _isEditing => widget.existing != null;

  @override
  void initState() {
    super.initState();
    final h = widget.existing;
    _name = TextEditingController(text: h?.name ?? '');
    _code = TextEditingController(text: h?.code ?? '');
    _owner = TextEditingController(text: h?.ownerLabel ?? '');
    _marketValue = TextEditingController(text: _fmt(h?.marketValue));
    _pnl = TextEditingController(text: _fmt(h?.holdingPnl));
    _shares = TextEditingController(text: _fmt(h?.shares, decimals: 4));
    _unitCost = TextEditingController(text: _fmt(h?.unitCost, decimals: 4));
    _currentPrice =
        TextEditingController(text: _fmt(h?.currentPrice, decimals: 4));
    _takeProfitPct = TextEditingController(text: _fmt(h?.takeProfitPct));
    _stopLossPct = TextEditingController(text: _fmt(h?.stopLossPct));
    _fundamentalNote = TextEditingController(text: h?.fundamentalNote ?? '');
    _exitNote = TextEditingController(text: h?.exitTargetNote ?? '');
    _channel = h?.channel ?? 'broker';
    _shareClass = h?.shareClass ?? 'etf';
    final defaultBucket = widget.config.targetAllocations.isNotEmpty
        ? widget.config.targetAllocations.first.code
        : 'cn_broad';
    _bucket = h?.bucket ?? defaultBucket;
    _fundamentalStatus = h?.fundamentalStatus ?? 'healthy';
    _autoDca = h?.autoDcaActive ?? false;
  }

  static String _fmt(double? v, {int decimals = 2}) {
    if (v == null) return '';
    return v == v.roundToDouble()
        ? v.toStringAsFixed(0)
        : v.toStringAsFixed(decimals);
  }

  @override
  void dispose() {
    _name.dispose();
    _code.dispose();
    _owner.dispose();
    _marketValue.dispose();
    _pnl.dispose();
    _shares.dispose();
    _unitCost.dispose();
    _currentPrice.dispose();
    _takeProfitPct.dispose();
    _stopLossPct.dispose();
    _fundamentalNote.dispose();
    _exitNote.dispose();
    super.dispose();
  }

  Future<void> _save() async {
    final name = _name.text.trim();
    if (name.isEmpty || _submitting) return;
    final mv = double.tryParse(_marketValue.text.trim());
    if (mv == null || mv < 0) {
      showWealthToast(context, '请填写有效的当前市值');
      return;
    }
    final pnl = double.tryParse(_pnl.text.trim()) ?? 0;

    double? tp;
    final tpRaw = _takeProfitPct.text.trim();
    if (tpRaw.isNotEmpty) {
      tp = double.tryParse(tpRaw);
      if (tp == null || tp < -50 || tp > 500) {
        showWealthToast(context, '目标止盈线需在 -50% 到 500% 之间');
        return;
      }
    }

    double? sl;
    final slRaw = _stopLossPct.text.trim();
    if (slRaw.isNotEmpty) {
      sl = double.tryParse(slRaw);
      if (sl == null) {
        showWealthToast(context, '请填写有效的风控/止损线百分比');
        return;
      }
      // 兼容输入正数（如填 15 自动转为 -15%）
      if (sl > 0) sl = -sl;
      if (sl < -90 || sl > 0) {
        showWealthToast(context, '风控/止损线需在 -90% 到 0% 之间');
        return;
      }
    }

    final fundNote = _fundamentalNote.text.trim().isEmpty
        ? null
        : _fundamentalNote.text.trim();
    final session = WoScope.of(context);
    final fid = session.currentFamilyId;
    if (fid == null) return;

    setState(() => _submitting = true);
    final nav = Navigator.of(context);
    try {
      if (_isEditing) {
        await session.api.updateWealthHolding(
          fid,
          widget.existing!.id,
          name: name,
          code: _code.text.trim().isEmpty ? null : _code.text.trim(),
          channel: _channel,
          shareClass: _shareClass,
          bucket: _bucket,
          ownerLabel: _owner.text.trim().isEmpty ? null : _owner.text.trim(),
          marketValue: mv,
          holdingPnl: pnl,
          shares: double.tryParse(_shares.text.trim()),
          unitCost: double.tryParse(_unitCost.text.trim()),
          currentPrice: double.tryParse(_currentPrice.text.trim()),
          exitTargetNote:
              _exitNote.text.trim().isEmpty ? null : _exitNote.text.trim(),
          autoDcaActive: _autoDca,
          takeProfitPct: tp,
          stopLossPct: sl,
          fundamentalStatus: _fundamentalStatus,
          fundamentalNote: fundNote,
        );
      } else {
        await session.api.createWealthHolding(
          fid,
          name: name,
          code: _code.text.trim().isEmpty ? null : _code.text.trim(),
          channel: _channel,
          shareClass: _shareClass,
          bucket: _bucket,
          ownerLabel: _owner.text.trim().isEmpty ? null : _owner.text.trim(),
          marketValue: mv,
          holdingPnl: pnl,
          shares: double.tryParse(_shares.text.trim()),
          unitCost: double.tryParse(_unitCost.text.trim()),
          currentPrice: double.tryParse(_currentPrice.text.trim()),
          exitTargetNote:
              _exitNote.text.trim().isEmpty ? null : _exitNote.text.trim(),
          autoDcaActive: _autoDca,
          takeProfitPct: tp,
          stopLossPct: sl,
          fundamentalStatus: _fundamentalStatus,
          fundamentalNote: fundNote,
        );
      }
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
    final bucketChoices = <({String code, String label})>[
      for (final b in widget.config.targetAllocations)
        (code: b.code, label: '${b.emoji} ${b.label}'),
      (
        code: legacyExitBucket,
        label:
            '${specialBucketEmoji(legacyExitBucket)} ${specialBucketLabel(legacyExitBucket)}',
      ),
      (
        code: satelliteIsolatedBucket,
        label:
            '${specialBucketEmoji(satelliteIsolatedBucket)} ${specialBucketLabel(satelliteIsolatedBucket)}',
      ),
    ];

    return WoScaffold(
      backgroundColor: wo.bg,
      appBar: WoAppBar(title: Text(_isEditing ? '编辑持仓' : '新增持仓')),
      body: SafeArea(
        child: SingleChildScrollView(
          padding: const EdgeInsets.all(WoTokens.space4),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              Text('归属资产大类', style: t.labelMedium?.copyWith(color: wo.fgMid)),
              const SizedBox(height: 6),
              Wrap(
                spacing: 8,
                runSpacing: 6,
                children: [
                  for (final b in bucketChoices)
                    WoChoiceChip(
                      label: Text(b.label),
                      selected: _bucket == b.code,
                      onSelected: (_) => setState(() => _bucket = b.code),
                    ),
                ],
              ),
              const SizedBox(height: WoTokens.space3),
              WoTextField(
                controller: _name,
                maxLength: 60,
                onChanged: (_) => setState(() {}),
                decoration: const InputDecoration(
                  labelText: '标的名称',
                  hintText: '例如：沪深300ETF / 黄金ETF华安',
                ),
              ),
              const SizedBox(height: WoTokens.space2),
              Row(
                children: [
                  Expanded(
                    child: WoTextField(
                      controller: _code,
                      maxLength: 20,
                      decoration: const InputDecoration(
                        labelText: '代码（可选）',
                        hintText: '如 510300',
                      ),
                    ),
                  ),
                  const SizedBox(width: 12),
                  Expanded(
                    child: WoTextField(
                      controller: _owner,
                      maxLength: 24,
                      decoration: const InputDecoration(
                        labelText: '账户标签（可选）',
                        hintText: '如 家庭主账户 / 老公个股',
                      ),
                    ),
                  ),
                ],
              ),
              const SizedBox(height: WoTokens.space2),
              Text('持有渠道', style: t.labelMedium?.copyWith(color: wo.fgMid)),
              const SizedBox(height: 6),
              Wrap(
                spacing: 8,
                children: [
                  for (final c in channelOptions)
                    WoChoiceChip(
                      label: Text(channelLabel(c)),
                      selected: _channel == c,
                      onSelected: (_) => setState(() => _channel = c),
                    ),
                ],
              ),
              const SizedBox(height: WoTokens.space2),
              Text('份额类型', style: t.labelMedium?.copyWith(color: wo.fgMid)),
              const SizedBox(height: 6),
              Wrap(
                spacing: 8,
                runSpacing: 4,
                children: [
                  for (final sc in shareClassOptions)
                    WoChoiceChip(
                      label: Text(shareClassLabel(sc)),
                      selected: _shareClass == sc,
                      onSelected: (_) => setState(() => _shareClass = sc),
                    ),
                ],
              ),
              const SizedBox(height: WoTokens.space3),
              Row(
                children: [
                  Expanded(
                    child: WoTextField(
                      controller: _marketValue,
                      keyboardType:
                          const TextInputType.numberWithOptions(decimal: true),
                      decoration: const InputDecoration(
                        labelText: '当前市值/金额',
                        prefixText: '¥ ',
                      ),
                    ),
                  ),
                  const SizedBox(width: 12),
                  Expanded(
                    child: WoTextField(
                      controller: _pnl,
                      keyboardType: const TextInputType.numberWithOptions(
                        decimal: true,
                        signed: true,
                      ),
                      decoration: const InputDecoration(
                        labelText: '累计持有盈亏',
                        hintText: '亏损填负数',
                        prefixText: '¥ ',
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
                      controller: _shares,
                      keyboardType:
                          const TextInputType.numberWithOptions(decimal: true),
                      decoration: const InputDecoration(labelText: '份额（可选）'),
                    ),
                  ),
                  const SizedBox(width: 8),
                  Expanded(
                    child: WoTextField(
                      controller: _unitCost,
                      keyboardType:
                          const TextInputType.numberWithOptions(decimal: true),
                      decoration: const InputDecoration(labelText: '保本价（可选）'),
                    ),
                  ),
                  const SizedBox(width: 8),
                  Expanded(
                    child: WoTextField(
                      controller: _currentPrice,
                      keyboardType:
                          const TextInputType.numberWithOptions(decimal: true),
                      decoration: const InputDecoration(labelText: '现价（可选）'),
                    ),
                  ),
                ],
              ),
              const SizedBox(height: WoTokens.space3),
              Text('止盈 / 止损与基本面状态',
                  style: t.labelMedium?.copyWith(color: wo.fgMid)),
              const SizedBox(height: 6),
              Builder(builder: (ctx) {
                final defs = defaultThresholdsForBucket(_bucket);
                return Row(
                  children: [
                    Expanded(
                      child: WoTextField(
                        controller: _takeProfitPct,
                        keyboardType: const TextInputType.numberWithOptions(
                          decimal: true,
                          signed: true,
                        ),
                        decoration: InputDecoration(
                          labelText: '目标止盈线 (%)',
                          hintText: defs.tp != null
                              ? '留空默认 +${defs.tp!.toStringAsFixed(0)}'
                              : '留空按策略',
                          suffixText: '%',
                        ),
                      ),
                    ),
                    const SizedBox(width: 12),
                    Expanded(
                      child: WoTextField(
                        controller: _stopLossPct,
                        keyboardType: const TextInputType.numberWithOptions(
                          decimal: true,
                          signed: true,
                        ),
                        decoration: InputDecoration(
                          labelText: '风控/止损线 (%)',
                          hintText: defs.sl != null
                              ? '留空默认 ${defs.sl!.toStringAsFixed(0)}'
                              : '如 -15',
                          suffixText: '%',
                        ),
                      ),
                    ),
                  ],
                );
              }),
              const SizedBox(height: WoTokens.space2),
              Text('当前基本面判断（AI 研报同步或手动调整）',
                  style: t.labelMedium?.copyWith(color: wo.fgMid)),
              const SizedBox(height: 6),
              Wrap(
                spacing: 8,
                children: [
                  for (final fs in fundamentalStatusOptions)
                    WoChoiceChip(
                      label: Text(fundamentalStatusLabel(fs)),
                      selected: _fundamentalStatus == fs,
                      onSelected: (_) =>
                          setState(() => _fundamentalStatus = fs),
                    ),
                ],
              ),
              const SizedBox(height: 4),
              Text(
                '基本面稳健时跌破风控线仅提醒体检，避免卖在底部；仅在基本面走弱且破线时才触发止损提醒。',
                style: t.labelSmall?.copyWith(color: wo.fgDim),
              ),
              const SizedBox(height: WoTokens.space2),
              WoTextField(
                controller: _fundamentalNote,
                maxLines: 2,
                maxLength: 300,
                decoration: const InputDecoration(
                  labelText: '基本面依据备注（可选）',
                  hintText: '例如：指数覆盖核心龙头，分红与现金流健康，可越跌越稳拿',
                ),
              ),
              const SizedBox(height: WoTokens.space2),
              WoTextField(
                controller: _exitNote,
                maxLines: 2,
                maxLength: 300,
                decoration: const InputDecoration(
                  labelText: '退出/持有纪律备注（可选）',
                  hintText: '例如：已停补，等反弹减亏分批置换沪深300',
                ),
              ),
              SwitchListTile(
                contentPadding: EdgeInsets.zero,
                title: const Text('目前仍在自动定投'),
                subtitle: const Text('如已暂停定投请保持关闭'),
                value: _autoDca,
                onChanged: (v) => setState(() => _autoDca = v),
              ),
              const SizedBox(height: WoTokens.space4),
              WoFilledButton(
                onPressed: (_name.text.trim().isNotEmpty && !_submitting)
                    ? _save
                    : null,
                child: _submitting
                    ? const SizedBox(
                        width: 18,
                        height: 18,
                        child: WoProgressIndicator(strokeWidth: 2),
                      )
                    : Text(_isEditing ? '保存修改' : '保存持仓'),
              ),
              const SizedBox(height: WoTokens.space6),
            ],
          ),
        ),
      ),
    );
  }
}
