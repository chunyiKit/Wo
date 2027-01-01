import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:wo/data/api_client.dart';
import 'package:wo/data/models.dart';
import 'package:wo/data/wo_api.dart';
import 'package:wo/data/wo_session.dart';
import 'package:wo/features/plugins/accounting/accounting_annual_view.dart';
import 'package:wo/features/plugins/accounting/accounting_page.dart';
import 'package:wo/features/plugins/accounting/expense_categories.dart';
import 'package:wo/theme/wo_theme.dart';

Map<String, dynamic> _envelope(Object? data) => {
      'success': true,
      'data': data,
      'error': null,
      'meta': null,
    };

Map<String, dynamic> _annualJson({
  required int year,
  required double monthlyBudget,
  required List<Map<String, dynamic>> activeMonths,
  required List<Map<String, dynamic>> categories,
  required List<int> availableYears,
}) {
  final byMonth = {
    for (final m in activeMonths) m['month'] as int: m,
  };
  final months = <Map<String, dynamic>>[];
  var budgetedTotal = 0.0;
  var excludedTotal = 0.0;
  var count = 0;
  var activeCount = 0;
  var over = 0;
  var within = 0;

  for (var m = 1; m <= 12; m++) {
    final row = byMonth[m];
    final budgeted = (row?['budgeted'] as num?)?.toDouble() ?? 0.0;
    final excluded = (row?['excluded'] as num?)?.toDouble() ?? 0.0;
    final cnt = (row?['count'] as num?)?.toInt() ?? 0;
    final total = budgeted + excluded;
    budgetedTotal += budgeted;
    excludedTotal += excluded;
    count += cnt;
    if (cnt > 0) {
      activeCount++;
      if (budgeted > monthlyBudget) {
        over++;
      } else {
        within++;
      }
    }
    months.add({
      'month': m,
      'total': total.toStringAsFixed(2),
      'budgeted_total': budgeted.toStringAsFixed(2),
      'excluded_total': excluded.toStringAsFixed(2),
      'remaining': (monthlyBudget - budgeted).toStringAsFixed(2),
      'count': cnt,
    });
  }

  final yearTotal = budgetedTotal + excludedTotal;
  final annualBudget = monthlyBudget * 12;
  final avg = activeCount > 0 ? yearTotal / activeCount : 0.0;

  return {
    'year': year,
    'year_total': yearTotal.toStringAsFixed(2),
    'budgeted_total': budgetedTotal.toStringAsFixed(2),
    'excluded_total': excludedTotal.toStringAsFixed(2),
    'monthly_budget': monthlyBudget.toStringAsFixed(2),
    'annual_budget': annualBudget.toStringAsFixed(2),
    'remaining': (annualBudget - budgetedTotal).toStringAsFixed(2),
    'transaction_count': count,
    'active_months': activeCount,
    'monthly_average': avg.toStringAsFixed(2),
    'over_budget_months': over,
    'within_budget_months': within,
    'months': months,
    'categories': categories,
    'available_years': availableYears,
  };
}

Future<({WoSession session, List<Uri> requests})> _createSession({
  required int currentYear,
}) async {
  final requests = <Uri>[];
  var monthlyBudget = 5000.0;
  final categories = [
    for (final c in expenseCategories)
      {'code': c.code, 'label': c.label, 'emoji': c.emoji},
  ];
  final prevYear = currentYear - 1;

  final client = MockClient((request) async {
    requests.add(request.url);
    final path = request.url.path;
    Object? data;

    if (path.endsWith('/me/bootstrap')) {
      data = {
        'user': {
          'id': 'u1',
          'username': 'owner',
          'display_name': '主理人',
          'avatar_emoji': '👤',
        },
        'current_family': {
          'id': 'f1',
          'name': '我的家',
          'emoji': '🏡',
          'member_count': 1,
          'pet_count': 0,
          'my_role': 'owner',
          'my_unread_count': 0,
        },
        'families': [
          {
            'id': 'f1',
            'name': '我的家',
            'emoji': '🏡',
            'member_count': 1,
            'pet_count': 0,
            'my_role': 'owner',
            'my_unread_count': 0,
          },
        ],
        'installed_plugins': [],
        'unread_count': 0,
      };
    } else if (path.endsWith('/plugins/accounting/categories')) {
      data = categories;
    } else if (path.endsWith('/plugins/accounting/budget') &&
        request.method == 'PUT') {
      final body = jsonDecode(request.body) as Map<String, dynamic>;
      monthlyBudget = (body['monthly_amount'] as num).toDouble();
      data = {'monthly_amount': monthlyBudget.toStringAsFixed(2)};
    } else if (path.endsWith('/plugins/accounting/summary')) {
      data = {
        'month_total': '1200.00',
        'budget': monthlyBudget.toStringAsFixed(2),
        'remaining': (monthlyBudget - 1200.0).toStringAsFixed(2),
        'budgeted_total': '1200.00',
        'excluded_total': '0.00',
      };
    } else if (path.endsWith('/plugins/accounting/transactions')) {
      data = [
        {
          'id': 'e1',
          'family_id': 'f1',
          'amount': '1200.00',
          'category': 'dining',
          'note': '聚餐',
          'exclude_from_budget': false,
          'created_by': 'u1',
          'creator_name': '主理人',
          'creator_emoji': '👤',
          'creator_avatar_url': null,
          'created_at': '$currentYear-03-10T12:00:00Z',
        },
      ];
    } else if (path.endsWith('/plugins/accounting/annual-summary')) {
      final reqYear =
          int.tryParse(request.url.queryParameters['year'] ?? '') ??
              currentYear;
      if (reqYear == currentYear) {
        data = _annualJson(
          year: currentYear,
          monthlyBudget: monthlyBudget,
          activeMonths: [
            {'month': 1, 'budgeted': 3200, 'excluded': 0, 'count': 4},
            {'month': 3, 'budgeted': 5600, 'excluded': 400, 'count': 6},
          ],
          categories: [
            {
              'category': 'dining',
              'total': '6200.00',
              'budgeted_total': '5800.00',
              'excluded_total': '400.00',
              'count': 7,
            },
            {
              'category': 'shopping',
              'total': '3000.00',
              'budgeted_total': '3000.00',
              'excluded_total': '0.00',
              'count': 3,
            },
          ],
          availableYears: [currentYear, prevYear],
        );
      } else {
        data = _annualJson(
          year: reqYear,
          monthlyBudget: monthlyBudget,
          activeMonths: const [],
          categories: const [],
          availableYears: [currentYear, prevYear],
        );
      }
    } else {
      throw StateError('unexpected ${request.url}');
    }

    return http.Response(
      jsonEncode(_envelope(data)),
      200,
      headers: {'content-type': 'application/json; charset=utf-8'},
    );
  });

  final session = WoSession(
    api: WoApi(ApiClient(httpClient: client, baseUrl: 'http://test')),
  );
  await session.load();
  return (session: session, requests: requests);
}

Widget _app(WoSession session) => WoScope(
      session: session,
      child: MaterialApp(theme: WoTheme.light(), home: const AccountingPage()),
    );

void main() {
  test('formatAnnualMoney formats thousands, decimals, and negative values',
      () {
    expect(formatAnnualMoney(0), '¥0');
    expect(formatAnnualMoney(150), '¥150');
    expect(formatAnnualMoney(1234.5), '¥1,234.50');
    expect(formatAnnualMoney(60000), '¥60,000');
    expect(formatAnnualMoney(-420.25), '−¥420.25');
  });

  test('buildAnnualCategoryBreakdown sorts descending and groups unknown', () {
    const travel = ExpenseCategory('c_travel', '旅行', '✈️');
    final breakdown = buildAnnualCategoryBreakdown(
      const [
        AccountingCategoryTotal(category: 'pet', total: 200, count: 2),
        AccountingCategoryTotal(category: 'c_travel', total: 500, count: 1),
        AccountingCategoryTotal(category: 'legacy_a', total: 180, count: 1),
        AccountingCategoryTotal(category: 'legacy_b', total: 120, count: 2),
      ],
      categories: [...expenseCategories, travel],
    );

    expect(breakdown.map((e) => e.category.label), ['旅行', '其他', '宠物']);
    expect(breakdown[0].amount, 500);
    expect(breakdown[0].fraction, closeTo(0.5, 0.0001));
    expect(breakdown[1].amount, 300);
    expect(breakdown[1].count, 3);
    expect(breakdown[2].amount, 200);
  });

  testWidgets('年度视角展示年度总支出、预算执行、趋势图与分类占比，并支持切年与跳回月度明细',
      (tester) async {
    await tester.binding.setSurfaceSize(const Size(390, 844));
    addTearDown(() => tester.binding.setSurfaceSize(null));

    final currentYear = DateTime.now().year;
    final prevYear = currentYear - 1;
    final env = await _createSession(currentYear: currentYear);

    await tester.pumpWidget(_app(env.session));
    await tester.pumpAndSettle();

    // 默认在明细视角，尚未请求年度接口。
    expect(
      env.requests.any((u) => u.path.endsWith('/annual-summary')),
      isFalse,
    );

    // 切换到「年度」视角。
    await tester.tap(find.text('年度'));
    await tester.pumpAndSettle();

    expect(find.text('$currentYear年总支出'), findsOneWidget);
    expect(find.text('¥9,200'), findsWidgets);
    expect(find.text('¥60,000'), findsOneWidget);
    expect(find.text('¥51,200'), findsOneWidget); // 60,000 - 8,800 (不含 400 预算外)
    expect(find.text('1/2 月'), findsOneWidget);
    expect(find.text('超支 1 个月'), findsOneWidget);
    expect(
      find.byKey(const ValueKey('accounting-annual-progress')),
      findsOneWidget,
    );
    expect(
      find.byKey(const ValueKey('accounting-annual-chart')),
      findsOneWidget,
    );

    // 向下滚动可以看到年度分类饼图与占比。
    final pie = find.byKey(const ValueKey('accounting-annual-pie'));
    await tester.scrollUntilVisible(
      pie,
      300,
      scrollable: find.byType(Scrollable).first,
    );
    expect(pie, findsOneWidget);
    expect(find.textContaining('67.4%'), findsOneWidget);
    expect(find.textContaining('32.6%'), findsOneWidget);

    // 滚回顶部，点击「上一年」切换到空数据年份。
    final prevBtn = find.byKey(const ValueKey('annual-year-prev'));
    await tester.scrollUntilVisible(
      prevBtn,
      -300,
      scrollable: find.byType(Scrollable).first,
    );
    await tester.tap(prevBtn);
    await tester.pumpAndSettle();
    expect(find.text('$prevYear年总支出'), findsOneWidget);
    expect(find.text('$prevYear年暂无支出记录'), findsOneWidget);

    // 点「下一年」回到今年，再点击 3 月行跳回 3 月明细。
    await tester.tap(find.byKey(const ValueKey('annual-year-next')));
    await tester.pumpAndSettle();
    final marRow = find.byKey(const ValueKey('annual-month-row-3'));
    await tester.scrollUntilVisible(
      marRow,
      250,
      scrollable: find.byType(Scrollable).first,
    );
    await tester.ensureVisible(marRow);
    await tester.pumpAndSettle();
    await tester.tap(marRow);
    await tester.pumpAndSettle();

    // 已切回明细视角并请求了 3 月汇总。
    expect(
      env.requests.any(
        (u) =>
            u.path.endsWith('/summary') &&
            u.queryParameters['year'] == '$currentYear' &&
            u.queryParameters['month'] == '3',
      ),
      isTrue,
    );
    expect(find.textContaining('聚餐'), findsOneWidget);
    expect(tester.takeException(), isNull);
  });

  testWidgets('年度视角修改月预算后会同步刷新年度预算与剩余', (tester) async {
    await tester.binding.setSurfaceSize(const Size(390, 844));
    addTearDown(() => tester.binding.setSurfaceSize(null));

    final currentYear = DateTime.now().year;
    final env = await _createSession(currentYear: currentYear);

    await tester.pumpWidget(_app(env.session));
    await tester.pumpAndSettle();

    await tester.tap(find.text('年度'));
    await tester.pumpAndSettle();
    expect(find.text('¥60,000'), findsOneWidget);

    await tester.tap(find.byTooltip('设置预算'));
    await tester.pumpAndSettle();
    await tester.enterText(
      find.descendant(
        of: find.byType(AlertDialog),
        matching: find.byType(TextField),
      ),
      '6000',
    );
    await tester.tap(find.text('保存'));
    await tester.pumpAndSettle();

    // 月预算改为 6,000 后，年度预算刷新为 72,000，年度剩余为 72,000 - 8,800 = 63,200。
    expect(find.text('¥72,000'), findsOneWidget);
    expect(find.text('¥63,200'), findsOneWidget);
    expect(tester.takeException(), isNull);
  });
}
