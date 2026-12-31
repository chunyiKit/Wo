import 'package:cached_network_image/cached_network_image.dart';
import 'package:flutter/material.dart';

import '../../../data/api_client.dart';
import '../../../data/models.dart';
import '../../../data/wo_session.dart';
import '../../../theme/wo_tokens.dart';
import '../../../widgets/async_view.dart';
import '../../../widgets/wo_card.dart';
import 'recipe_detail_page.dart';
import 'recipe_style.dart';

/// 格式化点餐日期时间：`YYYY-MM-DD HH:MM`（含星期可选）。
String formatRecipeOrderDateTime(DateTime? dt, {bool includeWeekday = false}) {
  if (dt == null) return '时间未知';
  final local = dt.toLocal();
  final y = local.year.toString().padLeft(4, '0');
  final m = local.month.toString().padLeft(2, '0');
  final d = local.day.toString().padLeft(2, '0');
  final hh = local.hour.toString().padLeft(2, '0');
  final mm = local.minute.toString().padLeft(2, '0');
  final base = '$y-$m-$d $hh:$mm';
  if (!includeWeekday) return base;
  const weekdays = ['周一', '周二', '周三', '周四', '周五', '周六', '周日'];
  return '$base  ${weekdays[local.weekday - 1]}';
}

/// 菜品与份数摘要文案，例如「共 3 道菜」或「3 道菜 · 共 4 份」。
String recipeOrderCountLabel(RecipeOrder order) {
  if (order.totalQuantity == order.dishCount) {
    return '共 ${order.dishCount} 道菜';
  }
  return '${order.dishCount} 道菜 · 共 ${order.totalQuantity} 份';
}

/// 点餐详情页：展示下单日期时间、点餐人、备注与完整菜品明细。
///
/// 支持两种进入方式：
/// 1. 从通知 / 系统推送 deeplink（`wo://family/{fid}/plugins/recipe?order={id}`）直接进入，
///    此时仅传 [orderId]，由本页首屏拉取。
/// 2. 从「点餐记录」列表点入，同时传入 [initialOrder]，零闪烁直接渲染。
class RecipeOrderDetailPage extends StatefulWidget {
  const RecipeOrderDetailPage({
    super.key,
    required this.orderId,
    this.initialOrder,
  });

  final String orderId;
  final RecipeOrder? initialOrder;

  @override
  State<RecipeOrderDetailPage> createState() => _RecipeOrderDetailPageState();
}

class _RecipeOrderDetailPageState extends State<RecipeOrderDetailPage> {
  Future<RecipeOrder>? _future;
  RecipeOrder? _order;
  bool _loaded = false;
  bool _deleting = false;
  String? _openingRecipeId;

  @override
  void initState() {
    super.initState();
    _order = widget.initialOrder;
  }

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    if (!_loaded) {
      _loaded = true;
      if (_order == null) {
        _future = _fetch()..then(_store);
      } else {
        // 已有初始数据时静默拉一次最新状态（例如菜谱是否被删 / 封面变更）。
        _refreshSilently();
      }
    }
  }

  Future<RecipeOrder> _fetch() {
    final session = WoScope.of(context);
    final familyId = session.currentFamilyId;
    if (familyId == null) {
      return Future.error(ApiException('NO_FAMILY', '还没有加入家庭'));
    }
    return session.api.recipeOrder(familyId, widget.orderId);
  }

  void _store(RecipeOrder order) {
    if (mounted) setState(() => _order = order);
  }

  Future<void> _retry() {
    final next = _fetch()..then(_store);
    setState(() {
      _order = null;
      _future = next;
    });
    return next;
  }

  Future<void> _refreshSilently() async {
    try {
      final fresh = await _fetch();
      if (mounted) setState(() => _order = fresh);
    } catch (_) {
      // 已有数据时静默刷新失败保留旧内容。
    }
  }

  Future<void> _confirmDelete() async {
    if (_deleting || _order == null) return;
    final confirmed = await showWoDialog<bool>(
      context: context,
      builder: (ctx) => WoAlertDialog(
        title: const Text('删除点餐记录'),
        content: const Text('确定删除这条点餐记录吗？删除后无法恢复。'),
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

    final familyId = WoScope.of(context).currentFamilyId;
    if (familyId == null) return;

    setState(() => _deleting = true);
    try {
      await WoScope.api(context).deleteRecipeOrder(familyId, widget.orderId);
      if (mounted) Navigator.of(context).pop(true);
    } catch (e) {
      if (mounted) {
        setState(() => _deleting = false);
        _toast(e);
      }
    }
  }

  Future<void> _openRecipe(RecipeOrderItem item) async {
    if (!item.recipeExists || _openingRecipeId != null) return;
    final familyId = WoScope.of(context).currentFamilyId;
    if (familyId == null) return;

    setState(() => _openingRecipeId = item.recipeId);
    try {
      final recipe = await WoScope.api(context).recipe(familyId, item.recipeId);
      if (!mounted) return;
      await Navigator.of(context).push<bool>(
        MaterialPageRoute(builder: (_) => RecipeDetailPage(recipe: recipe)),
      );
      if (mounted) await _refreshSilently();
    } on ApiException catch (e) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        WoSnackBar(
          content: Text(e.statusCode == 404 ? '该菜谱已被删除' : e.message),
        ),
      );
      if (e.statusCode == 404) await _refreshSilently();
    } catch (e) {
      if (mounted) _toast(e);
    } finally {
      if (mounted) setState(() => _openingRecipeId = null);
    }
  }

  void _toast(Object error) {
    final msg = switch (error) {
      ApiException e => e.message,
      NetworkException e => e.message,
      _ => '操作失败，请稍后重试',
    };
    ScaffoldMessenger.of(context).showSnackBar(WoSnackBar(content: Text(msg)));
  }

  @override
  Widget build(BuildContext context) {
    final wo = context.wo;
    return WoScaffold(
      backgroundColor: wo.bg,
      appBar: WoAppBar(
        title: const Text('点餐详情'),
        actions: [
          if (_order != null)
            WoIconButton(
              tooltip: '删除记录',
              icon: const Icon(Icons.delete_outline),
              onPressed: _deleting ? null : _confirmDelete,
            ),
        ],
      ),
      body: SafeArea(
        child: _order != null
            ? _buildBody(context, _order!)
            : AsyncView<RecipeOrder>(
                future: _future ?? _fetch(),
                onRetry: _retry,
                builder: _buildBody,
              ),
      ),
    );
  }

  Widget _buildBody(BuildContext context, RecipeOrder order) {
    final wo = context.wo;
    final t = Theme.of(context).textTheme;
    final hasDiner = order.dinerName != null && order.dinerName!.isNotEmpty;
    final hasNote = order.note != null && order.note!.isNotEmpty;

    return RefreshIndicator(
      onRefresh: _refreshSilently,
      child: ListView(
        physics: const AlwaysScrollableScrollPhysics(),
        padding: const EdgeInsets.fromLTRB(
          WoTokens.space4,
          WoTokens.space4,
          WoTokens.space4,
          WoTokens.space8,
        ),
        children: [
          WoCard(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Row(
                  children: [
                    Container(
                      width: 44,
                      height: 44,
                      decoration: BoxDecoration(
                        color: wo.accentSoft,
                        borderRadius: BorderRadius.circular(14),
                      ),
                      alignment: Alignment.center,
                      child: const Text('🛎️', style: TextStyle(fontSize: 22)),
                    ),
                    const SizedBox(width: WoTokens.space3),
                    Expanded(
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Text(
                            hasDiner ? '${order.dinerName}的点餐' : '家庭菜单点餐',
                            style: t.titleMedium?.copyWith(
                              fontWeight: FontWeight.w700,
                            ),
                          ),
                          const SizedBox(height: 3),
                          Row(
                            children: [
                              Icon(Icons.schedule, size: 14, color: wo.fgDim),
                              const SizedBox(width: 4),
                              Expanded(
                                child: Text(
                                  formatRecipeOrderDateTime(
                                    order.createdAt,
                                    includeWeekday: true,
                                  ),
                                  style: t.bodySmall?.copyWith(color: wo.fgMid),
                                ),
                              ),
                            ],
                          ),
                        ],
                      ),
                    ),
                  ],
                ),
                const SizedBox(height: WoTokens.space3),
                Wrap(
                  spacing: WoTokens.space2,
                  runSpacing: WoTokens.space2,
                  children: [
                    _MetaPill(text: recipeOrderCountLabel(order)),
                    if (hasDiner) _MetaPill(text: '点餐人：${order.dinerName!}'),
                  ],
                ),
                if (hasNote) ...[
                  const SizedBox(height: WoTokens.space3),
                  Container(
                    width: double.infinity,
                    padding: const EdgeInsets.all(WoTokens.space3),
                    decoration: BoxDecoration(
                      color: wo.bgTint,
                      borderRadius: BorderRadius.circular(14),
                    ),
                    child: Row(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        const Text('📝', style: TextStyle(fontSize: 16)),
                        const SizedBox(width: WoTokens.space2),
                        Expanded(
                          child: Text(
                            order.note!,
                            style: t.bodyMedium?.copyWith(color: wo.fgMid),
                          ),
                        ),
                      ],
                    ),
                  ),
                ],
              ],
            ),
          ),
          const SizedBox(height: WoTokens.space5),
          Row(
            children: [
              Icon(
                Icons.restaurant_menu_outlined,
                size: 18,
                color: wo.accentDeep,
              ),
              const SizedBox(width: WoTokens.space2),
              Text(
                '已点菜品',
                style: t.titleMedium?.copyWith(fontWeight: FontWeight.w700),
              ),
              const Spacer(),
              Text(
                recipeOrderCountLabel(order),
                style: t.bodySmall?.copyWith(color: wo.fgMid),
              ),
            ],
          ),
          const SizedBox(height: WoTokens.space3),
          WoCard(
            padding: const EdgeInsets.symmetric(
              horizontal: WoTokens.space3,
              vertical: WoTokens.space2,
            ),
            child: Column(
              children: [
                for (var i = 0; i < order.items.length; i++) ...[
                  if (i > 0) Divider(height: 1, color: wo.hairline),
                  _OrderItemTile(
                    item: order.items[i],
                    opening: _openingRecipeId == order.items[i].recipeId,
                    onTap: order.items[i].recipeExists
                        ? () => _openRecipe(order.items[i])
                        : null,
                  ),
                ],
              ],
            ),
          ),
          const SizedBox(height: WoTokens.space3),
          Text(
            '点击菜品可直接查看对应菜谱的食材与做法步骤。',
            style: t.bodySmall?.copyWith(color: wo.fgDim),
            textAlign: TextAlign.center,
          ),
        ],
      ),
    );
  }
}

class _MetaPill extends StatelessWidget {
  const _MetaPill({required this.text});

  final String text;

  @override
  Widget build(BuildContext context) {
    final wo = context.wo;
    final t = Theme.of(context).textTheme;
    return Container(
      padding: const EdgeInsets.symmetric(
        horizontal: WoTokens.space3,
        vertical: 4,
      ),
      decoration: BoxDecoration(
        color: wo.accentSoft,
        borderRadius: BorderRadius.circular(WoTokens.chipRadius),
      ),
      child: Text(
        text,
        style: t.labelMedium?.copyWith(
          color: wo.accentDeep,
          fontWeight: FontWeight.w600,
        ),
      ),
    );
  }
}

class _OrderItemTile extends StatelessWidget {
  const _OrderItemTile({
    required this.item,
    required this.opening,
    this.onTap,
  });

  final RecipeOrderItem item;
  final bool opening;
  final VoidCallback? onTap;

  @override
  Widget build(BuildContext context) {
    final wo = context.wo;
    final t = Theme.of(context).textTheme;
    final subtitle = !item.recipeExists
        ? '菜谱已删除'
        : (item.category.isNotEmpty ? item.category : null);

    return InkWell(
      onTap: onTap,
      borderRadius: BorderRadius.circular(12),
      child: Padding(
        padding: const EdgeInsets.symmetric(vertical: WoTokens.space3),
        child: Row(
          children: [
            _OrderItemThumb(item: item),
            const SizedBox(width: WoTokens.space3),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    item.name,
                    style: t.titleSmall?.copyWith(fontWeight: FontWeight.w700),
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                  ),
                  if (subtitle != null) ...[
                    const SizedBox(height: 2),
                    Text(
                      subtitle,
                      style: t.bodySmall?.copyWith(color: wo.fgDim),
                    ),
                  ],
                ],
              ),
            ),
            const SizedBox(width: WoTokens.space2),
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
                '×${item.quantity}',
                style: t.labelMedium?.copyWith(
                  color: wo.accentDeep,
                  fontWeight: FontWeight.w700,
                ),
              ),
            ),
            if (opening) ...[
              const SizedBox(width: WoTokens.space2),
              const SizedBox(
                width: 16,
                height: 16,
                child: WoProgressIndicator(strokeWidth: 2),
              ),
            ] else if (item.recipeExists) ...[
              const SizedBox(width: 4),
              Icon(Icons.chevron_right, size: 18, color: wo.fgDim),
            ],
          ],
        ),
      ),
    );
  }
}

class _OrderItemThumb extends StatelessWidget {
  const _OrderItemThumb({required this.item});

  final RecipeOrderItem item;

  @override
  Widget build(BuildContext context) {
    final fallback = DecoratedBox(
      decoration: BoxDecoration(
        color: recipeTintFor(item.name.isNotEmpty ? item.name : item.emoji),
      ),
      child: Center(
        child: Text(item.emoji, style: const TextStyle(fontSize: 22)),
      ),
    );
    final api = WoScope.api(context);
    final url = api.recipeOrderItemCoverUrl(item);

    return ClipRRect(
      borderRadius: BorderRadius.circular(12),
      child: SizedBox(
        width: 48,
        height: 48,
        child: url == null
            ? fallback
            : CachedNetworkImage(
                imageUrl: url,
                httpHeaders: api.imageHeaders,
                fit: BoxFit.cover,
                memCacheWidth: (48 * MediaQuery.of(context).devicePixelRatio)
                    .round(),
                placeholder: (_, __) => fallback,
                errorWidget: (_, __, ___) => fallback,
              ),
      ),
    );
  }
}
