import 'package:flutter/material.dart';

import '../../../data/models.dart';
import '../../../data/wo_session.dart';
import '../../../theme/wo_tokens.dart';
import '../../../widgets/wo_card.dart';
import 'wealth_common.dart';

/// 持仓截图批量识别结果核对页：
/// 用户可核对每条识别出的名称/金额/盈亏/归属大类，查看是否匹配更新已有持仓，
/// 修改无误后一键批量写入。
class WealthScanReviewPage extends StatefulWidget {
  const WealthScanReviewPage({
    super.key,
    required this.config,
    required this.scanResult,
  });

  final WealthConfig config;
  final WealthHoldingScanResult scanResult;

  @override
  State<WealthScanReviewPage> createState() => _WealthScanReviewPageState();
}

class _WealthScanReviewPageState extends State<WealthScanReviewPage> {
  late List<WealthHoldingScanDraft> _drafts;
  late List<bool> _selected;
  bool _submitting = false;

  @override
  void initState() {
    super.initState();
    _drafts = List.of(widget.scanResult.items);
    _selected = List.filled(_drafts.length, true);
  }

  int get _selectedCount => _selected.where((e) => e).length;

  Future<void> _editDraft(int index) async {
    final draft = _drafts[index];
    final nameCtrl = TextEditingController(text: draft.name);
    final mvCtrl = TextEditingController(text: draft.marketValue.toStringAsFixed(2));
    final pnlCtrl = TextEditingController(text: draft.holdingPnl.toStringAsFixed(2));
    var bucket = draft.bucket;
    var autoDca = draft.autoDcaActive;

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

    final updated = await showWoDialog<WealthHoldingScanDraft>(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setLocal) => WoAlertDialog(
          title: const Text('微调识别结果'),
          content: SingleChildScrollView(
            child: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                WoTextField(
                  controller: nameCtrl,
                  decoration: const InputDecoration(labelText: '名称'),
                ),
                const SizedBox(height: 8),
                WoTextField(
                  controller: mvCtrl,
                  keyboardType:
                      const TextInputType.numberWithOptions(decimal: true),
                  decoration: const InputDecoration(
                    labelText: '当前市值',
                    prefixText: '¥ ',
                  ),
                ),
                const SizedBox(height: 8),
                WoTextField(
                  controller: pnlCtrl,
                  keyboardType: const TextInputType.numberWithOptions(
                    decimal: true,
                    signed: true,
                  ),
                  decoration: const InputDecoration(
                    labelText: '累计盈亏',
                    prefixText: '¥ ',
                  ),
                ),
                const SizedBox(height: 10),
                Wrap(
                  spacing: 6,
                  runSpacing: 4,
                  children: [
                    for (final b in bucketChoices)
                      WoChoiceChip(
                        label: Text(b.label),
                        selected: bucket == b.code,
                        onSelected: (_) => setLocal(() => bucket = b.code),
                      ),
                  ],
                ),
                SwitchListTile(
                  contentPadding: EdgeInsets.zero,
                  title: const Text('仍在自动定投'),
                  value: autoDca,
                  onChanged: (v) => setLocal(() => autoDca = v),
                ),
              ],
            ),
          ),
          actions: [
            WoTextButton(
              onPressed: () => Navigator.of(ctx).pop(),
              child: const Text('取消'),
            ),
            WoFilledButton(
              onPressed: () {
                final mv = double.tryParse(mvCtrl.text.trim()) ?? draft.marketValue;
                final pnl = double.tryParse(pnlCtrl.text.trim()) ?? draft.holdingPnl;
                Navigator.of(ctx).pop(
                  draft.copyWith(
                    name: nameCtrl.text.trim().isEmpty
                        ? draft.name
                        : nameCtrl.text.trim(),
                    marketValue: mv,
                    holdingPnl: pnl,
                    bucket: bucket,
                    autoDcaActive: autoDca,
                  ),
                );
              },
              child: const Text('确认'),
            ),
          ],
        ),
      ),
    );
    nameCtrl.dispose();
    mvCtrl.dispose();
    pnlCtrl.dispose();

    if (updated != null && mounted) {
      setState(() => _drafts[index] = updated);
    }
  }

  Future<void> _applyBatch() async {
    if (_submitting || _selectedCount == 0) return;
    final session = WoScope.of(context);
    final fid = session.currentFamilyId;
    if (fid == null) return;

    final picked = <WealthHoldingScanDraft>[
      for (var i = 0; i < _drafts.length; i++)
        if (_selected[i]) _drafts[i],
    ];
    setState(() => _submitting = true);
    final nav = Navigator.of(context);
    try {
      final res = await session.api.batchUpsertWealthHoldings(fid, picked);
      if (!mounted) return;
      showWealthToast(
        context,
        '导入完成：新增 ${res.created} 条，更新 ${res.updated} 条',
      );
      nav.pop(true);
    } catch (e) {
      if (mounted) {
        setState(() => _submitting = false);
        showWealthToast(context, wealthErrorMessage(e));
      }
    }
  }

  String _bucketLabel(String code) {
    for (final b in widget.config.targetAllocations) {
      if (b.code == code) return '${b.emoji} ${b.label}';
    }
    return '${specialBucketEmoji(code)} ${specialBucketLabel(code)}';
  }

  @override
  Widget build(BuildContext context) {
    final wo = context.wo;
    final t = Theme.of(context).textTheme;

    return WoScaffold(
      backgroundColor: wo.bg,
      appBar: WoAppBar(title: Text('核对识别结果（${_drafts.length}条）')),
      body: SafeArea(
        child: Column(
          children: [
            if (widget.scanResult.warnings.isNotEmpty)
              Padding(
                padding: const EdgeInsets.fromLTRB(16, 12, 16, 0),
                child: WoCard(
                  color: wo.warning.withValues(alpha: 0.12),
                  padding: const EdgeInsets.all(12),
                  child: Text(
                    widget.scanResult.warnings.join('\n'),
                    style: t.bodySmall?.copyWith(color: wo.warning),
                  ),
                ),
              ),
            Expanded(
              child: ListView.separated(
                padding: const EdgeInsets.all(WoTokens.space4),
                itemCount: _drafts.length,
                separatorBuilder: (_, __) =>
                    const SizedBox(height: WoTokens.space2),
                itemBuilder: (context, index) {
                  final d = _drafts[index];
                  final isUpdate = d.matchedHoldingId != null;
                  return WoCard(
                    onTap: () => _editDraft(index),
                    padding: const EdgeInsets.all(WoTokens.space3),
                    child: Row(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Checkbox(
                          value: _selected[index],
                          onChanged: (v) =>
                              setState(() => _selected[index] = v ?? false),
                        ),
                        Expanded(
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              Row(
                                children: [
                                  Expanded(
                                    child: Text(
                                      d.name,
                                      style: t.bodyMedium?.copyWith(
                                        fontWeight: FontWeight.w600,
                                      ),
                                    ),
                                  ),
                                  Container(
                                    padding: const EdgeInsets.symmetric(
                                      horizontal: 6,
                                      vertical: 2,
                                    ),
                                    decoration: BoxDecoration(
                                      color: (isUpdate
                                              ? wealthGreen
                                              : wo.accent)
                                          .withValues(alpha: 0.14),
                                      borderRadius: BorderRadius.circular(999),
                                    ),
                                    child: Text(
                                      isUpdate ? '更新已有' : '新增',
                                      style: TextStyle(
                                        fontSize: 11,
                                        color: isUpdate
                                            ? wealthGreen
                                            : wo.accent,
                                        fontWeight: FontWeight.w600,
                                      ),
                                    ),
                                  ),
                                ],
                              ),
                              const SizedBox(height: 4),
                              Text(
                                '${_bucketLabel(d.bucket)} · ${channelLabel(d.channel)} · ${shareClassLabel(d.shareClass)}'
                                '${d.code != null ? ' · ${d.code}' : ''}',
                                style: t.labelSmall?.copyWith(color: wo.fgDim),
                              ),
                              const SizedBox(height: 4),
                              Row(
                                children: [
                                  Text(
                                    '市值 ${formatYuan(d.marketValue)}',
                                    style: t.bodySmall?.copyWith(
                                      fontWeight: FontWeight.w700,
                                    ),
                                  ),
                                  const SizedBox(width: 10),
                                  Text(
                                    '盈亏 ${formatYuan(d.holdingPnl, sign: true)}',
                                    style: t.bodySmall?.copyWith(
                                      color: pnlColor(d.holdingPnl, wo),
                                      fontWeight: FontWeight.w600,
                                    ),
                                  ),
                                ],
                              ),
                              if (isUpdate && d.previousMarketValue != null) ...[
                                const SizedBox(height: 2),
                                Text(
                                  '将更新「${d.matchedHoldingName}」：旧 ${formatYuan(d.previousMarketValue!)} → 新 ${formatYuan(d.marketValue)}',
                                  style:
                                      t.labelSmall?.copyWith(color: wo.fgMid),
                                ),
                              ],
                            ],
                          ),
                        ),
                        Icon(Icons.edit_outlined, size: 16, color: wo.fgDim),
                      ],
                    ),
                  );
                },
              ),
            ),
            Padding(
              padding: const EdgeInsets.fromLTRB(16, 8, 16, 16),
              child: SizedBox(
                width: double.infinity,
                child: WoFilledButton(
                  onPressed: (_selectedCount > 0 && !_submitting)
                      ? _applyBatch
                      : null,
                  child: _submitting
                      ? const SizedBox(
                          width: 18,
                          height: 18,
                          child: WoProgressIndicator(strokeWidth: 2),
                        )
                      : Text('确认导入已勾选（$_selectedCount 条）'),
                ),
              ),
            ),
          ],
        ),
      ),
    );
  }
}
