import 'package:flutter_test/flutter_test.dart';
import 'package:wo/data/models.dart';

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
}
