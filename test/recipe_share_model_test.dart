import 'package:flutter_test/flutter_test.dart';
import 'package:wo/data/models.dart';
import 'package:wo/features/plugins/recipe/recipe_order_detail_page.dart';

void main() {
  group('RecipeShare.fromJson', () {
    test('parses enabled share payload', () {
      final share = RecipeShare.fromJson({
        'enabled': true,
        'token': 'AbCdEfGh12345678',
        'share_url': 'http://198.51.100.10:8088/s/recipe/AbCdEfGh12345678',
        'created_at': '2026-12-30T11:15:00Z',
      });

      expect(share.enabled, isTrue);
      expect(share.token, 'AbCdEfGh12345678');
      expect(
        share.shareUrl,
        'http://198.51.100.10:8088/s/recipe/AbCdEfGh12345678',
      );
      expect(share.createdAt, isNotNull);
    });

    test('parses disabled share payload', () {
      final share = RecipeShare.fromJson({
        'enabled': false,
        'token': null,
        'share_url': null,
        'created_at': null,
      });

      expect(share.enabled, isFalse);
      expect(share.token, isNull);
      expect(share.shareUrl, isNull);
      expect(share.createdAt, isNull);
    });
  });

  group('RecipeOrder.fromJson & helpers', () {
    test('parses order payload with items, counts, and timestamp', () {
      final order = RecipeOrder.fromJson({
        'id': '019000a0-1100-7000-8000-000000000099',
        'family_id': '019000a0-1100-7000-8000-000000000001',
        'diner_name': '小宝',
        'note': '少辣',
        'dish_count': 2,
        'total_quantity': 3,
        'created_at': '2026-12-31T04:15:00Z',
        'items': [
          {
            'recipe_id': '019000a0-1100-7000-8000-000000000010',
            'name': '番茄炒蛋',
            'emoji': '🍅',
            'category': '晚餐',
            'quantity': 2,
            'cover_url':
                '/api/v1/families/f1/plugins/recipe/recipes/r1/cover?v=1',
            'recipe_exists': true,
          },
          {
            'recipe_id': '019000a0-1100-7000-8000-000000000011',
            'name': '红烧肉',
            'emoji': '🥩',
            'category': '晚餐',
            'quantity': 1,
            'cover_url': null,
            'recipe_exists': false,
          },
        ],
      });

      expect(order.id, '019000a0-1100-7000-8000-000000000099');
      expect(order.dinerName, '小宝');
      expect(order.note, '少辣');
      expect(order.dishCount, 2);
      expect(order.totalQuantity, 3);
      expect(order.createdAt, isNotNull);
      expect(order.items, hasLength(2));
      expect(order.items[0].hasCover, isTrue);
      expect(order.items[0].recipeExists, isTrue);
      expect(order.items[1].hasCover, isFalse);
      expect(order.items[1].recipeExists, isFalse);
      expect(recipeOrderCountLabel(order), '2 道菜 · 共 3 份');
    });

    test('formats single-portion order label and local datetime cleanly', () {
      final order = RecipeOrder(
        id: 'o1',
        familyId: 'f1',
        dishCount: 2,
        totalQuantity: 2,
        createdAt: DateTime(2026, 12, 31, 12, 5),
      );
      expect(recipeOrderCountLabel(order), '共 2 道菜');
      expect(formatRecipeOrderDateTime(order.createdAt), '2026-12-31 12:05');
      expect(
        formatRecipeOrderDateTime(order.createdAt, includeWeekday: true),
        '2026-12-31 12:05  周四',
      );
      expect(formatRecipeOrderDateTime(null), '时间未知');
    });
  });
}
