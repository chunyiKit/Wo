import 'package:flutter/material.dart';

import '../../../data/models.dart';
import '../../../data/wo_session.dart';
import '../../../theme/wo_tokens.dart';
import '../../../widgets/async_view.dart';
import '../../../widgets/wo_card.dart';
import '../../../widgets/wo_cinema.dart';
import 'recipe_order_detail_page.dart';
import 'recipe_share_sheet.dart';

/// 菜谱分享点餐记录列表页（按时间倒序，仅记录日期时间与所点菜品，无流转状态）。
class RecipeOrderListPage extends StatefulWidget {
  const RecipeOrderListPage({super.key, this.recipeCount = 0});

  final int recipeCount;

  @override
  State<RecipeOrderListPage> createState() => _RecipeOrderListPageState();
}

class _RecipeOrderListPageState extends State<RecipeOrderListPage> {
  // `_future` 仅驱动首屏加载；后续刷新 / 删除返回后静默就地替换 `_items`，不闪。
  late Future<List<RecipeOrder>> _future;
  List<RecipeOrder>? _items;
  bool _loaded = false;

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    if (!_loaded) {
      _loaded = true;
      _future = _fetch()..then(_store);
    }
  }

  Future<List<RecipeOrder>> _fetch() {
    final session = WoScope.of(context);
    final familyId = session.currentFamilyId;
    return familyId == null
        ? Future.value(const <RecipeOrder>[])
        : session.api.recipeOrders(familyId);
  }

  void _store(List<RecipeOrder> list) {
    if (mounted) setState(() => _items = list);
  }

  Future<void> _retry() {
    final next = _fetch()..then(_store);
    setState(() {
      _items = null;
      _future = next;
    });
    return next;
  }

  Future<void> _refreshSilently() async {
    try {
      final list = await _fetch();
      if (mounted) setState(() => _items = list);
    } catch (_) {
      // 拉取失败保留当前列表，不打断浏览。
    }
  }

  Future<void> _openDetail(RecipeOrder order) async {
    final changed = await Navigator.of(context).push<bool>(
      MaterialPageRoute(
        builder: (_) => RecipeOrderDetailPage(
          orderId: order.id,
          initialOrder: order,
        ),
      ),
    );
    if (changed == true) await _refreshSilently();
  }

  Future<void> _openShare() async {
    await showRecipeShareSheet(context, recipeCount: widget.recipeCount);
  }

  @override
  Widget build(BuildContext context) {
    final wo = context.wo;
    return WoScaffold(
      backgroundColor: wo.bg,
      appBar: const WoAppBar(title: Text('点餐记录')),
      body: SafeArea(
        child: _items != null
            ? _buildBody(context, _items!)
            : AsyncView<List<RecipeOrder>>(
                future: _future,
                onRetry: _retry,
                builder: _buildBody,
              ),
      ),
    );
  }

  Widget _buildBody(BuildContext context, List<RecipeOrder> items) {
    if (items.isEmpty) {
      return RefreshIndicator(
        onRefresh: _refreshSilently,
        child: ListView(
          physics: const AlwaysScrollableScrollPhysics(),
          children: [
            const SizedBox(height: 96),
            _EmptyOrders(onShare: _openShare),
          ],
        ),
      );
    }

    return RefreshIndicator(
      onRefresh: _refreshSilently,
      child: ListView.separated(
        physics: const AlwaysScrollableScrollPhysics(),
        padding: const EdgeInsets.fromLTRB(
          WoTokens.space4,
          WoTokens.space4,
          WoTokens.space4,
          WoTokens.space8,
        ),
        itemCount: items.length,
        separatorBuilder: (_, __) => const SizedBox(height: WoTokens.space3),
        itemBuilder: (_, i) => _OrderCard(
          order: items[i],
          onTap: () => _openDetail(items[i]),
        ),
      ),
    );
  }
}

class _OrderCard extends StatelessWidget {
  const _OrderCard({required this.order, required this.onTap});

  final RecipeOrder order;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    final wo = context.wo;
    final t = Theme.of(context).textTheme;
    final hasDiner = order.dinerName != null && order.dinerName!.isNotEmpty;
    final hasNote = order.note != null && order.note!.isNotEmpty;
    final previewItems = order.items.take(6).toList();
    final extraCount = order.items.length - previewItems.length;

    return WoCard(
      onTap: onTap,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              const Text('🛎️', style: TextStyle(fontSize: 18)),
              const SizedBox(width: WoTokens.space2),
              Expanded(
                child: Text(
                  formatRecipeOrderDateTime(order.createdAt),
                  style: t.titleSmall?.copyWith(fontWeight: FontWeight.w700),
                ),
              ),
              Container(
                padding: const EdgeInsets.symmetric(
                  horizontal: WoTokens.space2,
                  vertical: 3,
                ),
                decoration: BoxDecoration(
                  color: wo.accentSoft,
                  borderRadius: BorderRadius.circular(WoTokens.chipRadius),
                ),
                child: Text(
                  recipeOrderCountLabel(order),
                  style: t.labelSmall?.copyWith(
                    color: wo.accentDeep,
                    fontWeight: FontWeight.w700,
                  ),
                ),
              ),
            ],
          ),
          if (hasDiner) ...[
            const SizedBox(height: WoTokens.space2),
            Text(
              '点餐人：${order.dinerName!}',
              style: t.bodySmall?.copyWith(
                color: wo.fgMid,
                fontWeight: FontWeight.w600,
              ),
            ),
          ],
          const SizedBox(height: WoTokens.space3),
          Wrap(
            spacing: WoTokens.space2,
            runSpacing: WoTokens.space2,
            children: [
              for (final item in previewItems)
                Container(
                  padding: const EdgeInsets.symmetric(
                    horizontal: WoTokens.space2,
                    vertical: 4,
                  ),
                  decoration: BoxDecoration(
                    color: wo.bgTint,
                    borderRadius: BorderRadius.circular(10),
                  ),
                  child: Text(
                    item.quantity > 1
                        ? '${item.emoji} ${item.name} ×${item.quantity}'
                        : '${item.emoji} ${item.name}',
                    style: t.bodySmall?.copyWith(color: wo.fg),
                  ),
                ),
              if (extraCount > 0)
                Container(
                  padding: const EdgeInsets.symmetric(
                    horizontal: WoTokens.space2,
                    vertical: 4,
                  ),
                  decoration: BoxDecoration(
                    color: wo.bgTint,
                    borderRadius: BorderRadius.circular(10),
                  ),
                  child: Text(
                    '等 +$extraCount 道',
                    style: t.bodySmall?.copyWith(color: wo.fgMid),
                  ),
                ),
            ],
          ),
          if (hasNote) ...[
            const SizedBox(height: WoTokens.space3),
            Row(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Icon(Icons.notes_outlined, size: 15, color: wo.fgDim),
                const SizedBox(width: 4),
                Expanded(
                  child: Text(
                    order.note!,
                    style: t.bodySmall?.copyWith(color: wo.fgMid),
                    maxLines: 2,
                    overflow: TextOverflow.ellipsis,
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

class _EmptyOrders extends StatelessWidget {
  const _EmptyOrders({required this.onShare});

  final VoidCallback onShare;

  @override
  Widget build(BuildContext context) {
    final wo = context.wo;
    final t = Theme.of(context).textTheme;
    return Center(
      child: Padding(
        padding: const EdgeInsets.all(WoTokens.space6),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            const WoEmptyMark(icon: Icons.receipt_long_outlined),
            const SizedBox(height: WoTokens.space4),
            Text('还没有点餐记录', style: t.titleMedium),
            const SizedBox(height: WoTokens.space2),
            Text(
              '分享家庭菜单二维码后，家人或朋友扫码点好提交，这里会记录日期时间与所点菜品，并第一时间在 App 内通知你。',
              style: t.bodyMedium?.copyWith(color: wo.fgMid),
              textAlign: TextAlign.center,
            ),
            const SizedBox(height: WoTokens.space5),
            WoFilledButton.icon(
              onPressed: onShare,
              icon: const Icon(Icons.qr_code_2, size: 18),
              label: const Text('去分享菜单'),
            ),
          ],
        ),
      ),
    );
  }
}
