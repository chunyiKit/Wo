import 'api_client.dart';
import 'app_update.dart';
import 'models.dart';

/// 业务仓库：把后端端点封装成带类型的方法。页面只跟它打交道。
class WoApi {
  WoApi(this._client);

  final ApiClient _client;

  String get userId => _client.userId;
  set userId(String value) => _client.userId = value;

  /// 会话令牌（Bearer）。登录后设置，登出清空。
  String get authToken => _client.authToken;
  set authToken(String value) => _client.authToken = value;

  /// 后端 host（不含 /api/v1）。下载 APK 等需要拼完整地址时用。
  String get baseUrl => _client.baseUrl;

  // ── 应用内更新 ───────────────────────────────────────────────
  /// 取后端最新发布版本；尚未发布任何版本时返回 null。
  Future<AppRelease?> latestRelease() async {
    final data = await _client.get('/app/version');
    if (data == null) return null;
    return AppRelease.fromJson(data as Map<String, dynamic>);
  }

  // ── 认证 ────────────────────────────────────────────────────
  /// 新号码注册；已有账号必须校验密码，无密码旧账号安全拒绝。
  Future<AuthResult> login(String phone, String password) async =>
      AuthResult.fromJson(
        await _client.post(
          '/auth/login',
          body: {'phone': phone, 'password': password},
        ) as Map<String, dynamic>,
      );

  /// 登出:撤销当前会话令牌(后端删除会话行,令牌立即失效)。幂等。
  Future<void> logout() => _client.post('/auth/logout');

  /// 修改当前登录用户的密码。已设密码时需提供正确的原密码。
  Future<void> changePassword({
    required String oldPassword,
    required String newPassword,
  }) =>
      _client.post(
        '/auth/change-password',
        body: {'old_password': oldPassword, 'new_password': newPassword},
      );

  set onSessionInvalid(Future<void> Function()? callback) =>
      _client.onSessionInvalid = callback;

  Future<void> logoutAll() => _client.post('/auth/logout-all');

  Future<Map<String, dynamic>> createRecoveryCode(String password) async =>
      await _client.post('/auth/recovery-code', body: {'password': password})
          as Map<String, dynamic>;

  Future<void> resetPassword(
          {required String phone,
          required String recoveryCode,
          required String newPassword,}) =>
      _client.post('/auth/reset-password', body: {
        'phone': phone,
        'recovery_code': recoveryCode,
        'new_password': newPassword,
      },);

  /// 已中断登录的响应可能稍后到达；仅撤销它签发的令牌。
  Future<void> discardLoginToken(String token) async {
    final client = ApiClient(baseUrl: baseUrl, authToken: token, userId: '');
    try {
      await client.post('/auth/logout');
    } finally {
      client.close();
    }
  }

  // ── 启动 / 我 ────────────────────────────────────────────────
  Future<Bootstrap> bootstrap() async => Bootstrap.fromJson(
        await _client.get('/me/bootstrap') as Map<String, dynamic>,
      );

  Future<Me> me() async =>
      Me.fromJson(await _client.get('/me') as Map<String, dynamic>);

  Future<List<Family>> myFamilies() async {
    final data = await _client.get('/me/families') as List;
    return data.map((e) => Family.fromJson(e as Map<String, dynamic>)).toList();
  }

  /// 更新当前用户资料（目前支持昵称）。仅传需要变更的字段。
  Future<WoUser> updateMe({String? displayName}) async {
    final data = await _client.patch(
      '/me',
      body: {
        if (displayName != null) 'display_name': displayName,
      },
    );
    return WoUser.fromJson(data as Map<String, dynamic>);
  }

  /// 上传/替换当前用户头像。返回更新后的用户（avatar_version 已 +1）。
  Future<WoUser> uploadMyAvatar({
    required List<int> bytes,
    String filename = 'avatar.jpg',
  }) async {
    final data = await _client.uploadFile(
      '/me/avatar',
      bytes: bytes,
      filename: filename,
    );
    return WoUser.fromJson(data as Map<String, dynamic>);
  }

  // ── 通知偏好 ─────────────────────────────────────────────────
  /// 读取当前用户的通知偏好（总推送开关 + 各来源开关）。
  Future<NotificationPreferences> notificationPreferences() async =>
      NotificationPreferences.fromJson(
        await _client.get('/me/notification-preferences')
            as Map<String, dynamic>,
      );

  /// 部分更新通知偏好：仅传需要变更的字段。返回更新后的完整偏好。
  Future<NotificationPreferences> updateNotificationPreferences({
    bool? pushEnabled,
    Map<String, bool>? sources,
  }) async {
    final data = await _client.patch(
      '/me/notification-preferences',
      body: {
        if (pushEnabled != null) 'push_enabled': pushEnabled,
        if (sources != null && sources.isNotEmpty) 'sources': sources,
      },
    );
    return NotificationPreferences.fromJson(data as Map<String, dynamic>);
  }

  // ── AI 集成设置（按家庭 × 类型）─────────────────────────────
  /// 读取当前家庭四类 AI 模型配置（key 已脱敏，仅 has_key + 末 4 位）。
  Future<List<AiModelConfig>> aiModels(String familyId) async {
    final data = await _client.get('/families/$familyId/ai-models') as List;
    return data
        .map((e) => AiModelConfig.fromJson(e as Map<String, dynamic>))
        .toList();
  }

  /// 新建 / 更新某类型的模型配置（仅管理员）。
  /// [apiKey] 省略或为空表示保留原 key（编辑时无需重填）。
  Future<AiModelConfig> updateAiModel(
    String familyId,
    String aiType, {
    required String label,
    required String baseUrl,
    required String model,
    String? apiKey,
    bool enabled = true,
  }) async {
    final data = await _client.put(
      '/families/$familyId/ai-models/$aiType',
      body: {
        'label': label,
        'base_url': baseUrl,
        'model': model,
        if (apiKey != null && apiKey.isNotEmpty) 'api_key': apiKey,
        'enabled': enabled,
      },
    );
    return AiModelConfig.fromJson(data as Map<String, dynamic>);
  }

  /// 删除某类型配置（仅管理员）。
  Future<void> deleteAiModel(String familyId, String aiType) =>
      _client.delete('/families/$familyId/ai-models/$aiType');

  /// 连通测试（仅多模态 / 文本）。成功无返回，失败抛 ApiException。
  Future<void> testAiModel(String familyId, String aiType) =>
      _client.post('/families/$familyId/ai-models/$aiType/test');

  // ── 旅行插件 ─────────────────────────────────────────────────
  /// 当前家庭的全部旅行记录(按时间倒序;供地图与列表)。
  Future<List<TravelTrip>> travelTrips(String familyId) async {
    final data =
        await _client.get('/families/$familyId/plugins/travel/trips') as List;
    return data
        .map((e) => TravelTrip.fromJson(e as Map<String, dynamic>))
        .toList();
  }

  /// 新建旅行:上传一张原图 + 城市(名+经纬度)+ 可选具体地点 + 可选文案。
  /// 保存即返回;后台会用默认提示词(+地点)图生图、好了替换成生成图。
  Future<TravelTrip> createTravelTrip(
    String familyId, {
    required List<int> imageBytes,
    required String cityName,
    required double lng,
    required double lat,
    String? place,
    String? caption,
    String? memoryId,
  }) async {
    final data = await _client.uploadFile(
      '/families/$familyId/plugins/travel/trips',
      bytes: imageBytes,
      filename: 'travel.jpg',
      fields: {
        'city_name': cityName,
        'city_lng': '$lng',
        'city_lat': '$lat',
        if (place != null && place.isNotEmpty) 'place': place,
        if (caption != null && caption.isNotEmpty) 'caption': caption,
        if (memoryId != null && memoryId.isNotEmpty) 'memory_id': memoryId,
      },
    );
    return TravelTrip.fromJson(data as Map<String, dynamic>);
  }

  /// 重试生成(用于 ai_status=failed 的记录)。
  Future<TravelTrip> retryTravelImage(String familyId, String tripId) async {
    final data = await _client
        .post('/families/$familyId/plugins/travel/trips/$tripId/retry');
    return TravelTrip.fromJson(data as Map<String, dynamic>);
  }

  /// 设置 / 清除一段旅行关联的回忆(1 对 1)。传 null 解除关联。
  Future<TravelTrip> setTravelTripMemory(
    String familyId,
    String tripId,
    String? memoryId,
  ) async {
    final data = await _client.put(
      '/families/$familyId/plugins/travel/trips/$tripId/memory',
      body: {'memory_id': memoryId},
    );
    return TravelTrip.fromJson(data as Map<String, dynamic>);
  }

  /// 删除一段旅行(连同图片)。
  Future<void> deleteTravelTrip(String familyId, String tripId) =>
      _client.delete('/families/$familyId/plugins/travel/trips/$tripId');

  /// 移除头像，回退到 emoji。返回更新后的用户。
  Future<WoUser> deleteMyAvatar() async {
    final data = await _client.delete('/me/avatar');
    return WoUser.fromJson(data as Map<String, dynamic>);
  }

  /// 用户头像原图的完整地址（含 host）。没头像返回 null。
  String? userAvatarUrl(WoUser u) =>
      u.hasAvatar ? '${_client.baseUrl}${u.avatarUrl}' : null;

  // ── 家庭 ────────────────────────────────────────────────────
  Future<Family> createFamily({
    required String name,
    String? slogan,
    required String emoji,
  }) async {
    final data = await _client.post(
      '/families',
      body: {
        'name': name,
        if (slogan != null && slogan.isNotEmpty) 'slogan': slogan,
        'emoji': emoji,
      },
    );
    return Family.fromJson(data as Map<String, dynamic>);
  }

  Future<Family> getFamily(String familyId) async => Family.fromJson(
        await _client.get('/families/$familyId') as Map<String, dynamic>,
      );

  Future<Family> uploadFamilyBackground(
    String familyId, {
    required List<int> bytes,
  }) async {
    final data = await _client.uploadFile(
      '/families/$familyId/background',
      bytes: bytes,
      filename: 'background.jpg',
    );
    return Family.fromJson(data as Map<String, dynamic>);
  }

  Future<Family> resetFamilyBackground(String familyId) async =>
      Family.fromJson(
        await _client.delete('/families/$familyId/background')
            as Map<String, dynamic>,
      );

  Future<Family> switchFamily(String familyId) async => Family.fromJson(
        await _client.post('/families/$familyId/switch')
            as Map<String, dynamic>,
      );

  /// 修改家庭资料（名称/标语/emoji）。仅传需要变更的字段。owner/admin 才有权限。
  Future<Family> updateFamily(
    String familyId, {
    String? name,
    String? slogan,
    String? emoji,
  }) async {
    final data = await _client.patch(
      '/families/$familyId',
      body: {
        if (name != null) 'name': name,
        if (slogan != null) 'slogan': slogan,
        if (emoji != null) 'emoji': emoji,
      },
    );
    return Family.fromJson(data as Map<String, dynamic>);
  }

  Future<List<Member>> members(String familyId) async {
    final data = await _client.get('/families/$familyId/members') as List;
    return data.map((e) => Member.fromJson(e as Map<String, dynamic>)).toList();
  }

  /// 离开家庭（移除自己的成员身份）。主理人不能直接离开（后端返回 403）。
  Future<void> leaveFamily(String familyId) async {
    await _client.delete('/families/$familyId/members/me');
  }

  /// 修改成员角色（owner/admin 可操作，不能改主理人；目标角色限家人/管理员/孩子）。
  Future<Member> updateMemberRole(
    String familyId,
    String userId,
    String role,
  ) async {
    final data = await _client.patch(
      '/families/$familyId/members/$userId',
      body: {'role': role},
    );
    return Member.fromJson(data as Map<String, dynamic>);
  }

  /// 转让主理人（仅当前主理人可操作）。转让后自己降为管理员。
  Future<void> transferOwnership(String familyId, String newOwnerId) async {
    await _client.post(
      '/families/$familyId/transfer-ownership',
      body: {'new_owner_id': newOwnerId},
    );
  }

  // ── 邀请 ────────────────────────────────────────────────────
  Future<InvitationResult> createInvitation(
    String familyId, {
    String role = 'member',
    int ttlSeconds = 7 * 24 * 3600,
    String channel = 'link',
  }) async {
    final data = await _client.post(
      '/families/$familyId/invitations',
      body: {
        'role': role,
        'ttl_seconds': ttlSeconds,
        'channel': channel,
      },
    );
    return InvitationResult.fromJson(data as Map<String, dynamic>);
  }

  Future<InvitationPreview> previewInvitation(String code) async =>
      InvitationPreview.fromJson(
        await _client.get('/invitations/$code/preview') as Map<String, dynamic>,
      );

  Future<Family> acceptInvitation(String code) async => Family.fromJson(
        await _client.post('/invitations/$code/accept') as Map<String, dynamic>,
      );

  // ── 插件市场 ────────────────────────────────────────────────
  Future<List<Plugin>> plugins() async {
    final data = await _client.get('/plugins') as List;
    return data.map((e) => Plugin.fromJson(e as Map<String, dynamic>)).toList();
  }

  Future<Plugin> plugin(String pluginId) async => Plugin.fromJson(
        await _client.get('/plugins/$pluginId') as Map<String, dynamic>,
      );

  // ── 家庭已装插件 ────────────────────────────────────────────
  Future<List<InstalledPlugin>> installedPlugins(String familyId) async {
    final data = await _client.get('/families/$familyId/plugins') as List;
    return data
        .map((e) => InstalledPlugin.fromJson(e as Map<String, dynamic>))
        .toList();
  }

  Future<InstalledPlugin> installPlugin(
    String familyId,
    String pluginId,
  ) async {
    final data = await _client
        .post('/families/$familyId/plugins', body: {'plugin_id': pluginId});
    return InstalledPlugin.fromJson(data as Map<String, dynamic>);
  }

  Future<void> uninstallPlugin(String familyId, String installId) =>
      _client.delete('/families/$familyId/plugins/$installId');

  /// 更新某张已装卡片的配置（如纪念日卡绑定 `{anniversary_id: ...}`）。
  Future<InstalledPlugin> updatePluginConfig(
    String familyId,
    String installId,
    Map<String, dynamic> config,
  ) async {
    final data = await _client.patch(
      '/families/$familyId/plugins/$installId',
      body: {'config': config},
    );
    return InstalledPlugin.fromJson(data as Map<String, dynamic>);
  }

  /// 整体更新家庭首页布局。[items] 必须覆盖且仅覆盖所有已装插件，每项形如
  /// `{install_id, col, row, cw, ch}`。后端会校验越界 / 重叠后原子替换。
  Future<void> updateLayout(
    String familyId,
    List<Map<String, dynamic>> items,
  ) =>
      _client.put('/families/$familyId/layout', body: {'items': items});

  // ── 通知 ────────────────────────────────────────────────────
  Future<List<WoNotification>> notifications({int limit = 50}) async {
    final data =
        await _client.get('/notifications', query: {'limit': limit}) as List;
    return data
        .map((e) => WoNotification.fromJson(e as Map<String, dynamic>))
        .toList();
  }

  Future<void> markNotificationRead(String id) =>
      _client.patch('/notifications/$id/read');

  Future<int> markAllNotificationsRead() async {
    final data = await _client.post('/notifications/read-all');
    return ((data as Map<String, dynamic>)['marked'] as num?)?.toInt() ?? 0;
  }

  Future<void> deleteNotification(String id) =>
      _client.delete('/notifications/$id');

  // ── 家聊插件 ─────────────────────────────────────────────────
  /// 拉取服务端最近 7 天窗口内的聊天消息。传入游标时只返回游标之后的新消息。
  Future<
      ({
        List<ChatMessage> items,
        String? cursor,
        List<String>? activeMemberIds
      })> chatMessages(
    String familyId, {
    DateTime? afterCreatedAt,
    String? afterId,
    int limit = 100,
  }) async {
    final query = <String, dynamic>{'limit': limit};
    if (afterCreatedAt != null && afterId != null) {
      query['after_created_at'] = afterCreatedAt.toUtc().toIso8601String();
      query['after_id'] = afterId;
    }
    final page = await _client.getWithMeta(
      '/families/$familyId/plugins/chat/messages',
      query: query,
    );
    final data = page.data as List;
    return (
      items: data
          .map((e) => ChatMessage.fromJson(e as Map<String, dynamic>))
          .toList(),
      cursor: page.meta?['cursor'] as String?,
      activeMemberIds:
          (page.meta?['active_member_ids'] as List?)?.cast<String>(),
    );
  }

  Future<ChatMessage> sendChatText(
    String familyId, {
    required String clientId,
    required String body,
  }) async {
    final data = await _client.post(
      '/families/$familyId/plugins/chat/messages',
      body: {'client_id': clientId, 'body': body},
    );
    return ChatMessage.fromJson(data as Map<String, dynamic>);
  }

  Future<ChatMessage> sendChatImage(
    String familyId, {
    required String clientId,
    required List<int> bytes,
    String? body,
    String filename = 'chat.jpg',
  }) async {
    final data = await _client.uploadFile(
      '/families/$familyId/plugins/chat/messages/image',
      bytes: bytes,
      filename: filename,
      fields: {
        'client_id': clientId,
        if (body != null && body.trim().isNotEmpty) 'body': body.trim(),
      },
    );
    return ChatMessage.fromJson(data as Map<String, dynamic>);
  }

  String chatImageUrl(ChatImage image) => '${_client.baseUrl}${image.url}';

  // ── 设备推送 token ──────────────────────────────────────────
  /// 注册本机的极光 registration id，用于接收远程推送。后端按 registration id
  /// 幂等 upsert，重复调用安全。[platform] 取 'android' / 'ios'。
  Future<void> registerDevice({
    required String registrationId,
    required String platform,
  }) =>
      _client.post(
        '/devices/register',
        body: {'registration_id': registrationId, 'platform': platform},
      );

  /// 注销本机 token（登出时调用）。后端按 (registration id, 当前用户) 删除，
  /// 不存在也返回成功。
  Future<void> unregisterDevice(String registrationId) =>
      _client.delete('/devices/$registrationId');

  // ── 纪念日插件 ──────────────────────────────────────────────
  Future<List<Anniversary>> anniversaries(String familyId) async {
    final data = await _client
        .get('/families/$familyId/plugins/anniversary/dates') as List;
    return data
        .map((e) => Anniversary.fromJson(e as Map<String, dynamic>))
        .toList();
  }

  Future<Anniversary> createAnniversary(
    String familyId, {
    required String name,
    required DateTime eventDate,
    required String emoji,
    bool isLunar = false,
    String? note,
    bool notifyEnabled = false,
    int notifyDaysBefore = 0,
  }) async {
    final data = await _client.post(
      '/families/$familyId/plugins/anniversary/dates',
      body: {
        'name': name,
        'event_date': _formatDate(eventDate),
        'emoji': emoji,
        'is_lunar': isLunar,
        if (note != null && note.isNotEmpty) 'note': note,
        'notify_enabled': notifyEnabled,
        'notify_days_before': notifyDaysBefore,
      },
    );
    return Anniversary.fromJson(data as Map<String, dynamic>);
  }

  Future<Anniversary> updateAnniversary(
    String familyId,
    String id, {
    required String name,
    required DateTime eventDate,
    required String emoji,
    bool isLunar = false,
    String? note,
    bool notifyEnabled = false,
    int notifyDaysBefore = 0,
  }) async {
    final data = await _client.put(
      '/families/$familyId/plugins/anniversary/dates/$id',
      body: {
        'name': name,
        'event_date': _formatDate(eventDate),
        'emoji': emoji,
        'is_lunar': isLunar,
        'note': note,
        'notify_enabled': notifyEnabled,
        'notify_days_before': notifyDaysBefore,
      },
    );
    return Anniversary.fromJson(data as Map<String, dynamic>);
  }

  Future<void> deleteAnniversary(String familyId, String id) =>
      _client.delete('/families/$familyId/plugins/anniversary/dates/$id');

  // ── 菜谱插件 ────────────────────────────────────────────────
  Future<List<Recipe>> recipes(String familyId, {String? category}) async {
    final data = await _client.get(
      '/families/$familyId/plugins/recipe/recipes',
      query: (category != null && category.isNotEmpty)
          ? {'category': category}
          : null,
    ) as List;
    return data.map((e) => Recipe.fromJson(e as Map<String, dynamic>)).toList();
  }

  Future<Recipe> recipe(String familyId, String id) async {
    final data =
        await _client.get('/families/$familyId/plugins/recipe/recipes/$id');
    return Recipe.fromJson(data as Map<String, dynamic>);
  }

  Future<Recipe> createRecipe(
    String familyId, {
    required String name,
    required String emoji,
    required String category,
    required int minutes,
    required int difficulty,
    int? servings,
    String? note,
    List<RecipeIngredient> ingredients = const [],
    List<String> steps = const [],
  }) async {
    final data = await _client.post(
      '/families/$familyId/plugins/recipe/recipes',
      body: {
        'name': name,
        'emoji': emoji,
        'category': category,
        'minutes': minutes,
        'difficulty': difficulty,
        if (servings != null) 'servings': servings,
        if (note != null && note.isNotEmpty) 'note': note,
        'ingredients': ingredients.map((e) => e.toJson()).toList(),
        'steps': steps,
      },
    );
    return Recipe.fromJson(data as Map<String, dynamic>);
  }

  Future<Recipe> updateRecipe(
    String familyId,
    String id, {
    required String name,
    required String emoji,
    required String category,
    required int minutes,
    required int difficulty,
    int? servings,
    String? note,
    List<RecipeIngredient> ingredients = const [],
    List<String> steps = const [],
  }) async {
    final data = await _client.put(
      '/families/$familyId/plugins/recipe/recipes/$id',
      body: {
        'name': name,
        'emoji': emoji,
        'category': category,
        'minutes': minutes,
        'difficulty': difficulty,
        'servings': servings,
        'note': note,
        'ingredients': ingredients.map((e) => e.toJson()).toList(),
        'steps': steps,
      },
    );
    return Recipe.fromJson(data as Map<String, dynamic>);
  }

  Future<void> deleteRecipe(String familyId, String id) =>
      _client.delete('/families/$familyId/plugins/recipe/recipes/$id');

  /// 上传/替换菜谱封面照片。返回更新后的菜谱（cover_version 已 +1）。
  Future<Recipe> uploadRecipeCover(
    String familyId,
    String id, {
    required List<int> bytes,
    String filename = 'cover.jpg',
  }) async {
    final data = await _client.uploadFile(
      '/families/$familyId/plugins/recipe/recipes/$id/cover',
      bytes: bytes,
      filename: filename,
    );
    return Recipe.fromJson(data as Map<String, dynamic>);
  }

  /// 移除封面照片，菜谱回退到 emoji。返回更新后的菜谱。
  Future<Recipe> deleteRecipeCover(String familyId, String id) async {
    final data = await _client
        .delete('/families/$familyId/plugins/recipe/recipes/$id/cover');
    return Recipe.fromJson(data as Map<String, dynamic>);
  }

  /// 菜谱封面原图的完整地址（含 host）。没封面返回 null。
  String? recipeCoverUrl(Recipe r) =>
      r.hasCover ? '${_client.baseUrl}${r.coverUrl}' : null;

  /// 加载封面原图要带的鉴权头。
  Map<String, String> get imageHeaders => _client.imageHeaders;

  // ── 菜谱标签（家庭共享的分类清单）──────────────────────────
  Future<List<String>> recipeTags(String familyId) async {
    final data =
        await _client.get('/families/$familyId/plugins/recipe/tags') as List;
    return data.map((e) => e as String).toList();
  }

  /// 新建标签，返回更新后的完整标签列表。
  Future<List<String>> addRecipeTag(String familyId, String name) async {
    final data = await _client.post(
      '/families/$familyId/plugins/recipe/tags',
      body: {'name': name},
    ) as List;
    return data.map((e) => e as String).toList();
  }

  /// 删除标签，返回更新后的完整标签列表。
  Future<List<String>> deleteRecipeTag(String familyId, String name) async {
    final data = await _client.delete(
      '/families/$familyId/plugins/recipe/tags',
      query: {'name': name},
    ) as List;
    return data.map((e) => e as String).toList();
  }

  // ── 菜谱公开菜单分享（家庭级，永久有效，随时可关闭）─────────
  Future<RecipeShare> recipeShare(String familyId) async {
    final data =
        await _client.get('/families/$familyId/plugins/recipe/share');
    return RecipeShare.fromJson(data as Map<String, dynamic>);
  }

  /// 开启分享（幂等：若已开启则直接复用当前二维码与链接）。
  Future<RecipeShare> enableRecipeShare(String familyId) async {
    final data =
        await _client.post('/families/$familyId/plugins/recipe/share');
    return RecipeShare.fromJson(data as Map<String, dynamic>);
  }

  /// 关闭分享，已生成的二维码与链接立即失效。
  Future<RecipeShare> disableRecipeShare(String familyId) async {
    final data =
        await _client.delete('/families/$familyId/plugins/recipe/share');
    return RecipeShare.fromJson(data as Map<String, dynamic>);
  }

  // ── 菜谱分享点餐记录 ────────────────────────────────────────
  Future<List<RecipeOrder>> recipeOrders(
    String familyId, {
    int limit = 50,
  }) async {
    final data = await _client.get(
      '/families/$familyId/plugins/recipe/orders',
      query: {'limit': limit},
    ) as List;
    return data
        .map((e) => RecipeOrder.fromJson(e as Map<String, dynamic>))
        .toList();
  }

  Future<RecipeOrder> recipeOrder(String familyId, String orderId) async {
    final data = await _client
        .get('/families/$familyId/plugins/recipe/orders/$orderId');
    return RecipeOrder.fromJson(data as Map<String, dynamic>);
  }

  Future<void> deleteRecipeOrder(String familyId, String orderId) =>
      _client.delete('/families/$familyId/plugins/recipe/orders/$orderId');

  /// 点餐菜品对应菜谱封面的完整地址（含 host）。无封面或菜谱已删返回 null。
  String? recipeOrderItemCoverUrl(RecipeOrderItem item) =>
      item.hasCover ? '${_client.baseUrl}${item.coverUrl}' : null;

  // ── 家务插件 ────────────────────────────────────────────────
  /// 拉取家务列表。[done] 为空取全部，false 取未完成，true 取已完成。
  Future<List<Chore>> chores(String familyId, {bool? done}) async {
    final data = await _client.get(
      '/families/$familyId/plugins/chore/chores',
      query: done != null ? {'done': done} : null,
    ) as List;
    return data.map((e) => Chore.fromJson(e as Map<String, dynamic>)).toList();
  }

  Future<Chore> createChore(
    String familyId, {
    required String title,
    required String emoji,
    String? note,
    String? assignedTo,
    bool recurring = false,
  }) async {
    final data = await _client.post(
      '/families/$familyId/plugins/chore/chores',
      body: {
        'title': title,
        'emoji': emoji,
        'recurring': recurring,
        if (note != null && note.isNotEmpty) 'note': note,
        if (assignedTo != null && assignedTo.isNotEmpty)
          'assigned_to': assignedTo,
      },
    );
    return Chore.fromJson(data as Map<String, dynamic>);
  }

  /// 更新家务本体（标题/emoji/备注/负责人）。编辑页一次性提交完整状态，
  /// [assignedTo] 为空表示清除指派。完成状态用 complete/reopen 接口单独切换。
  Future<Chore> updateChore(
    String familyId,
    String id, {
    required String title,
    required String emoji,
    String? note,
    String? assignedTo,
    bool? recurring,
  }) async {
    final data = await _client.put(
      '/families/$familyId/plugins/chore/chores/$id',
      body: {
        'title': title,
        'emoji': emoji,
        'note': note,
        'assigned_to':
            (assignedTo != null && assignedTo.isNotEmpty) ? assignedTo : null,
        if (recurring != null) 'recurring': recurring,
      },
    );
    return Chore.fromJson(data as Map<String, dynamic>);
  }

  Future<void> deleteChore(String familyId, String id) =>
      _client.delete('/families/$familyId/plugins/chore/chores/$id');

  Future<Chore> completeChore(String familyId, String id) async {
    final data = await _client
        .post('/families/$familyId/plugins/chore/chores/$id/complete');
    return Chore.fromJson(data as Map<String, dynamic>);
  }

  Future<Chore> reopenChore(String familyId, String id) async {
    final data = await _client
        .post('/families/$familyId/plugins/chore/chores/$id/reopen');
    return Chore.fromJson(data as Map<String, dynamic>);
  }

  /// 手动提醒负责人（给 TA 发一条通知）。家务须已指派且未完成。
  Future<void> remindChore(String familyId, String id) =>
      _client.post('/families/$familyId/plugins/chore/chores/$id/remind');

  /// 一键重新匹配：把所有「每周重复」且已完成的家务重置为待做，负责人不变。
  /// 返回被重置的数量。
  Future<int> resetRecurringChores(String familyId) async {
    final data = await _client
        .post('/families/$familyId/plugins/chore/chores/reset-recurring');
    return (data as Map<String, dynamic>)['reset'] as int? ?? 0;
  }

  // ── 囤货铺插件 · 囤货库存 ──────────────────────────────────────
  /// 拉取囤货列表。[low] 为 true 时只取告急（数量见底）的项。
  Future<List<StockItem>> stockItems(String familyId, {bool? low}) async {
    final data = await _client.get(
      '/families/$familyId/plugins/stock/items',
      query: low != null ? {'low': low} : null,
    ) as List;
    return data
        .map((e) => StockItem.fromJson(e as Map<String, dynamic>))
        .toList();
  }

  Future<StockItem> createStockItem(
    String familyId, {
    required String name,
    required String emoji,
    required int qty,
    String? unit,
    int? lowAt,
    String? note,
  }) async {
    final data = await _client.post(
      '/families/$familyId/plugins/stock/items',
      body: {
        'name': name,
        'emoji': emoji,
        'qty': qty,
        if (unit != null && unit.isNotEmpty) 'unit': unit,
        if (lowAt != null) 'low_at': lowAt,
        if (note != null && note.isNotEmpty) 'note': note,
      },
    );
    return StockItem.fromJson(data as Map<String, dynamic>);
  }

  /// 更新囤货项。编辑页一次性提交完整状态，[unit]/[lowAt]/[note] 传 null 即清除。
  Future<StockItem> updateStockItem(
    String familyId,
    String id, {
    required String name,
    required String emoji,
    required int qty,
    String? unit,
    int? lowAt,
    String? note,
  }) async {
    final data = await _client.put(
      '/families/$familyId/plugins/stock/items/$id',
      body: {
        'name': name,
        'emoji': emoji,
        'qty': qty,
        'unit': (unit != null && unit.isNotEmpty) ? unit : null,
        'low_at': lowAt,
        'note': (note != null && note.isNotEmpty) ? note : null,
      },
    );
    return StockItem.fromJson(data as Map<String, dynamic>);
  }

  Future<void> deleteStockItem(String familyId, String id) =>
      _client.delete('/families/$familyId/plugins/stock/items/$id');

  /// 把一个囤货项加进采买清单（关联回该项）；已有未买的同项时返回那一条。
  Future<BuyItem> stockItemToBuy(String familyId, String id) async {
    final data = await _client
        .post('/families/$familyId/plugins/stock/items/$id/to-buy');
    return BuyItem.fromJson(data as Map<String, dynamic>);
  }

  // ── 囤货铺插件 · 采买待买清单 ──────────────────────────────────
  /// 拉取采买清单。[bought] 为空取全部，false 取待买，true 取已买。
  Future<List<BuyItem>> buyItems(String familyId, {bool? bought}) async {
    final data = await _client.get(
      '/families/$familyId/plugins/stock/buys',
      query: bought != null ? {'bought': bought} : null,
    ) as List;
    return data
        .map((e) => BuyItem.fromJson(e as Map<String, dynamic>))
        .toList();
  }

  Future<BuyItem> createBuyItem(
    String familyId, {
    required String name,
    required String emoji,
    String? wantQty,
    String? note,
  }) async {
    final data = await _client.post(
      '/families/$familyId/plugins/stock/buys',
      body: {
        'name': name,
        'emoji': emoji,
        if (wantQty != null && wantQty.isNotEmpty) 'want_qty': wantQty,
        if (note != null && note.isNotEmpty) 'note': note,
      },
    );
    return BuyItem.fromJson(data as Map<String, dynamic>);
  }

  Future<BuyItem> updateBuyItem(
    String familyId,
    String id, {
    required String name,
    required String emoji,
    String? wantQty,
    String? note,
  }) async {
    final data = await _client.put(
      '/families/$familyId/plugins/stock/buys/$id',
      body: {
        'name': name,
        'emoji': emoji,
        'want_qty': (wantQty != null && wantQty.isNotEmpty) ? wantQty : null,
        'note': (note != null && note.isNotEmpty) ? note : null,
      },
    );
    return BuyItem.fromJson(data as Map<String, dynamic>);
  }

  Future<void> deleteBuyItem(String familyId, String id) =>
      _client.delete('/families/$familyId/plugins/stock/buys/$id');

  /// 标记买到。[intoStockQty] 非空时把这些数量入库：关联项直接累加，
  /// 未关联则以这条待买新建一个囤货项。只在第一次确认时传数量。
  Future<BuyItem> markBuyBought(
    String familyId,
    String id, {
    int? intoStockQty,
  }) async {
    final data = await _client.post(
      '/families/$familyId/plugins/stock/buys/$id/bought',
      body: intoStockQty != null ? {'into_stock_qty': intoStockQty} : null,
    );
    return BuyItem.fromJson(data as Map<String, dynamic>);
  }

  Future<BuyItem> reopenBuyItem(String familyId, String id) async {
    final data =
        await _client.post('/families/$familyId/plugins/stock/buys/$id/reopen');
    return BuyItem.fromJson(data as Map<String, dynamic>);
  }

  // ── 记账插件 ────────────────────────────────────────────────
  Future<List<ExpenseCategory>> accountingCategories(String familyId) async {
    final data = await _client
        .get('/families/$familyId/plugins/accounting/categories') as List;
    return data
        .map((e) => ExpenseCategory.fromJson(e as Map<String, dynamic>))
        .toList();
  }

  Future<ExpenseCategory> createAccountingCategory(
    String familyId, {
    required String label,
    required String emoji,
  }) async {
    final data = await _client.post(
      '/families/$familyId/plugins/accounting/categories',
      body: {'label': label, 'emoji': emoji},
    );
    return ExpenseCategory.fromJson(data as Map<String, dynamic>);
  }

  Future<List<Expense>> expenses(
    String familyId, {
    int? year,
    int? month,
  }) async {
    final q = (year != null && month != null) ? '?year=$year&month=$month' : '';
    final data = await _client
        .get('/families/$familyId/plugins/accounting/transactions$q') as List;
    return data
        .map((e) => Expense.fromJson(e as Map<String, dynamic>))
        .toList();
  }

  Future<Expense> createExpense(
    String familyId, {
    required double amount,
    required String category,
    String? note,
    bool excludeFromBudget = false,
  }) async {
    final data = await _client.post(
      '/families/$familyId/plugins/accounting/transactions',
      body: {
        'amount': amount,
        'category': category,
        if (note != null && note.isNotEmpty) 'note': note,
        'exclude_from_budget': excludeFromBudget,
      },
    );
    return Expense.fromJson(data as Map<String, dynamic>);
  }

  Future<Expense> updateExpense(
    String familyId,
    String id, {
    required double amount,
    required String category,
    String? note,
    bool excludeFromBudget = false,
  }) async {
    final data = await _client.put(
      '/families/$familyId/plugins/accounting/transactions/$id',
      body: {
        'amount': amount,
        'category': category,
        'note': note,
        'exclude_from_budget': excludeFromBudget,
      },
    );
    return Expense.fromJson(data as Map<String, dynamic>);
  }

  Future<void> deleteExpense(String familyId, String id) =>
      _client.delete('/families/$familyId/plugins/accounting/transactions/$id');

  Future<AccountingSummary> accountingSummary(
    String familyId, {
    int? year,
    int? month,
  }) async {
    final q = (year != null && month != null) ? '?year=$year&month=$month' : '';
    final data =
        await _client.get('/families/$familyId/plugins/accounting/summary$q');
    return AccountingSummary.fromJson(data as Map<String, dynamic>);
  }

  Future<AccountingAnnualSummary> accountingAnnualSummary(
    String familyId, {
    int? year,
  }) async {
    final q = year != null ? '?year=$year' : '';
    final data = await _client
        .get('/families/$familyId/plugins/accounting/annual-summary$q');
    return AccountingAnnualSummary.fromJson(data as Map<String, dynamic>);
  }

  Future<double?> getBudget(String familyId) async {
    final data =
        await _client.get('/families/$familyId/plugins/accounting/budget')
            as Map<String, dynamic>;
    final raw = data['monthly_amount'];
    if (raw == null) return null;
    if (raw is num) return raw.toDouble();
    return double.tryParse(raw.toString());
  }

  Future<void> setBudget(String familyId, double amount) => _client.put(
        '/families/$familyId/plugins/accounting/budget',
        body: {'monthly_amount': amount},
      );

  /// 拍小票识别：上传一张小票 / 账单 / 付款截图，返回一笔「草稿」支出供用户确认。
  /// 后端不落库、不存图。AI 未开通或识别失败会抛 [ApiException]，调用方据此回退到
  /// 手动记一笔。
  Future<ReceiptDraft> scanReceipt(
    String familyId, {
    required List<int> bytes,
    String filename = 'receipt.jpg',
  }) async {
    final data = await _client.uploadFile(
      '/families/$familyId/plugins/accounting/receipt-scan',
      bytes: bytes,
      filename: filename,
    );
    return ReceiptDraft.fromJson(data as Map<String, dynamic>);
  }

  // ── 回忆插件 ────────────────────────────────────────────────
  /// 时间线一页（按 event_date 倒序，含每条的媒体与留言数）。keyset 游标分页：
  /// 传上一页 [MemoryPage.nextCursor] 取下一页，为 null 表示已到最早一条。
  Future<MemoryPage> memories(
    String familyId, {
    String? cursor,
    int limit = 20,
  }) async {
    final res = await _client.getWithMeta(
      '/families/$familyId/plugins/memory/memories',
      query: {'limit': limit, if (cursor != null) 'cursor': cursor},
    );
    final items = (res.data as List)
        .map((e) => Memory.fromJson(e as Map<String, dynamic>))
        .toList();
    final meta = res.meta;
    return MemoryPage(
      items: items,
      nextCursor: meta?['cursor'] as String?,
      total: (meta?['total'] as num?)?.toInt(),
    );
  }

  /// 翻完所有分页、返回全部回忆。仅供「需在全量里搜索」的场景（如旅行关联选择器），
  /// 时间线本身请用分页的 [memories]，不要一次拉全。
  Future<List<Memory>> memoriesAll(String familyId) async {
    final all = <Memory>[];
    String? cursor;
    do {
      final page = await memories(familyId, cursor: cursor, limit: 50);
      all.addAll(page.items);
      cursor = page.nextCursor;
    } while (cursor != null);
    return all;
  }

  /// 单条回忆详情（含媒体与全部留言）。
  Future<Memory> memory(String familyId, String id) async {
    final data =
        await _client.get('/families/$familyId/plugins/memory/memories/$id');
    return Memory.fromJson(data as Map<String, dynamic>);
  }

  Future<Memory> createMemory(
    String familyId, {
    required String title,
    String? clientId,
    String? body,
    String? mood,
    String? location,
    String visibility = 'family',
    required DateTime eventDate,
  }) async {
    final data = await _client.post(
      '/families/$familyId/plugins/memory/memories',
      body: {
        'title': title,
        if (clientId != null) 'client_id': clientId,
        if (body != null && body.isNotEmpty) 'body': body,
        if (mood != null && mood.isNotEmpty) 'mood': mood,
        if (location != null && location.isNotEmpty) 'location': location,
        'visibility': visibility,
        'event_date': _formatDate(eventDate),
      },
    );
    return Memory.fromJson(data as Map<String, dynamic>);
  }

  /// 更新回忆本体。可空字段传 null 表示清除（后端按 exclude_unset 处理，
  /// 这里所有键都显式带上，所以 null 会真正清掉旧值）。
  Future<Memory> updateMemory(
    String familyId,
    String id, {
    required String title,
    String? body,
    String? mood,
    String? location,
    required String visibility,
    required DateTime eventDate,
  }) async {
    final data = await _client.put(
      '/families/$familyId/plugins/memory/memories/$id',
      body: {
        'title': title,
        'body': (body != null && body.isNotEmpty) ? body : null,
        'mood': (mood != null && mood.isNotEmpty) ? mood : null,
        'location': (location != null && location.isNotEmpty) ? location : null,
        'visibility': visibility,
        'event_date': _formatDate(eventDate),
      },
    );
    return Memory.fromJson(data as Map<String, dynamic>);
  }

  Future<void> deleteMemory(String familyId, String id) =>
      _client.delete('/families/$familyId/plugins/memory/memories/$id');

  /// 给回忆挂一张照片或一段视频。[durationMs] 仅视频需要。
  Future<MemoryMedia> uploadMemoryMedia(
    String familyId,
    String memoryId, {
    required List<int> bytes,
    required String filename,
    int? durationMs,
    String? clientId,
  }) async {
    final data = await _client.uploadFile(
      '/families/$familyId/plugins/memory/memories/$memoryId/media',
      bytes: bytes,
      filename: filename,
      fields: {
        if (durationMs != null) 'duration_ms': '$durationMs',
        if (clientId != null) 'client_id': clientId,
      },
    );
    return MemoryMedia.fromJson(data as Map<String, dynamic>);
  }

  Future<void> deleteMemoryMedia(
    String familyId,
    String memoryId,
    String mediaId,
  ) =>
      _client.delete(
        '/families/$familyId/plugins/memory/memories/$memoryId/media/$mediaId',
      );

  Future<MemoryComment> addMemoryComment(
    String familyId,
    String memoryId,
    String body,
  ) async {
    final data = await _client.post(
      '/families/$familyId/plugins/memory/memories/$memoryId/comments',
      body: {'body': body},
    );
    return MemoryComment.fromJson(data as Map<String, dynamic>);
  }

  Future<void> deleteMemoryComment(
    String familyId,
    String memoryId,
    String commentId,
  ) =>
      _client.delete(
        '/families/$familyId/plugins/memory/memories/$memoryId/comments/$commentId',
      );

  /// 回忆媒体原图/视频的完整地址（含 host）。
  String memoryMediaUrl(MemoryMedia m) => '${_client.baseUrl}${m.url}';

  // ── 看电影插件 ──────────────────────────────────────────────────────
  /// 拉电影列表。[watched] 为空取全部,false 取想看,true 取看过。
  Future<List<Movie>> movies(String familyId, {bool? watched}) async {
    final data = await _client.get(
      '/families/$familyId/plugins/movie/movies',
      query: watched != null ? {'watched': watched} : null,
    ) as List;
    return data.map((e) => Movie.fromJson(e as Map<String, dynamic>)).toList();
  }

  Future<Movie> createMovie(
    String familyId, {
    required String title,
    String? note,
  }) async {
    final data = await _client.post(
      '/families/$familyId/plugins/movie/movies',
      body: {
        'title': title,
        if (note != null && note.isNotEmpty) 'note': note,
      },
    );
    return Movie.fromJson(data as Map<String, dynamic>);
  }

  /// 部分更新——任何字段可选;`watched` 翻转时后端会自动打 / 清时间戳。
  Future<Movie> updateMovie(
    String familyId,
    String id, {
    String? title,
    String? note,
    bool? watched,
  }) async {
    final body = <String, dynamic>{};
    if (title != null) body['title'] = title;
    if (note != null) body['note'] = note;
    if (watched != null) body['watched'] = watched;
    final data = await _client.put(
      '/families/$familyId/plugins/movie/movies/$id',
      body: body,
    );
    return Movie.fromJson(data as Map<String, dynamic>);
  }

  Future<void> deleteMovie(String familyId, String id) =>
      _client.delete('/families/$familyId/plugins/movie/movies/$id');

  /// 重新触发 AI 补充（简介/评分/海报）。用于补充失败后重试或刷新。
  Future<Movie> enrichMovie(String familyId, String id) async {
    final data = await _client
        .post('/families/$familyId/plugins/movie/movies/$id/enrich');
    return Movie.fromJson(data as Map<String, dynamic>);
  }

  /// 片库：TMDB 电影类型列表（筛选用）。
  Future<List<MovieGenre>> movieGenres(String familyId) async {
    final data = await _client
        .get('/families/$familyId/plugins/movie/discover/genres') as List;
    return data
        .map((e) => MovieGenre.fromJson(e as Map<String, dynamic>))
        .toList();
  }

  /// 片库：按类型 + 排序浏览 TMDB。[genreIds] 为空表示不限类型；
  /// [sort] ∈ {popular, rating, newest}；[page] 从 1 起。
  Future<List<DiscoverMovie>> movieDiscover(
    String familyId, {
    List<int> genreIds = const [],
    String sort = 'popular',
    int page = 1,
  }) async {
    final data = await _client.get(
      '/families/$familyId/plugins/movie/discover',
      query: {
        if (genreIds.isNotEmpty) 'genres': genreIds.join(','),
        'sort': sort,
        'page': page,
      },
    ) as List;
    return data
        .map((e) => DiscoverMovie.fromJson(e as Map<String, dynamic>))
        .toList();
  }

  /// 片库：按 TMDB id 把一部片加入「想看」，返回 pending 的新条目。
  Future<Movie> addMovieFromTmdb(String familyId, int tmdbId) async {
    final data = await _client.post(
      '/families/$familyId/plugins/movie/movies/from_tmdb',
      body: {'tmdb_id': tmdbId},
    );
    return Movie.fromJson(data as Map<String, dynamic>);
  }

  // ---- 家历（calendar）----------------------------------------------------

  Future<List<CalendarItem>> calendarItems(
    String familyId, {
    bool? done,
  }) async {
    final data = await _client.get(
      '/families/$familyId/plugins/calendar/items',
      query: done != null ? {'done': done} : null,
    ) as List;
    return data
        .map((e) => CalendarItem.fromJson(e as Map<String, dynamic>))
        .toList();
  }

  Future<CalendarItem> createCalendarItem(
    String familyId, {
    required String title,
    required String emoji,
    DateTime? eventDate,
    bool allDay = true,
    int? startMinute,
    String repeat = 'none',
    String? note,
    String? assignedTo,
    bool notifyEnabled = false,
    int notifyDaysBefore = 0,
  }) async {
    final data = await _client.post(
      '/families/$familyId/plugins/calendar/items',
      body: _calendarBody(
        title: title,
        emoji: emoji,
        eventDate: eventDate,
        allDay: allDay,
        startMinute: startMinute,
        repeat: repeat,
        note: note,
        assignedTo: assignedTo,
        notifyEnabled: notifyEnabled,
        notifyDaysBefore: notifyDaysBefore,
      ),
    );
    return CalendarItem.fromJson(data as Map<String, dynamic>);
  }

  /// 更新日程。编辑页一次性提交完整状态，故 [eventDate] / [assignedTo] 为空即表示
  /// 清空（无日期待办 / 取消指派）。完成状态用 complete/reopen 单独切换。
  Future<CalendarItem> updateCalendarItem(
    String familyId,
    String id, {
    required String title,
    required String emoji,
    DateTime? eventDate,
    bool allDay = true,
    int? startMinute,
    String repeat = 'none',
    String? note,
    String? assignedTo,
    bool notifyEnabled = false,
    int notifyDaysBefore = 0,
  }) async {
    final data = await _client.put(
      '/families/$familyId/plugins/calendar/items/$id',
      body: _calendarBody(
        title: title,
        emoji: emoji,
        eventDate: eventDate,
        allDay: allDay,
        startMinute: startMinute,
        repeat: repeat,
        note: note,
        assignedTo: assignedTo,
        notifyEnabled: notifyEnabled,
        notifyDaysBefore: notifyDaysBefore,
      ),
    );
    return CalendarItem.fromJson(data as Map<String, dynamic>);
  }

  /// 组装日程请求体。显式带上可空字段（event_date / assigned_to / start_minute），
  /// 让后端能区分「清空」与「不变」——编辑页提交完整状态，所以这里总是全量发送。
  Map<String, dynamic> _calendarBody({
    required String title,
    required String emoji,
    required DateTime? eventDate,
    required bool allDay,
    required int? startMinute,
    required String repeat,
    required String? note,
    required String? assignedTo,
    required bool notifyEnabled,
    required int notifyDaysBefore,
  }) {
    return {
      'title': title,
      'emoji': emoji,
      'event_date': eventDate == null ? null : _formatDate(eventDate),
      'all_day': allDay,
      'start_minute': allDay ? null : startMinute,
      'repeat': repeat,
      'note': (note != null && note.isNotEmpty) ? note : null,
      'assigned_to':
          (assignedTo != null && assignedTo.isNotEmpty) ? assignedTo : null,
      'notify_enabled': notifyEnabled,
      'notify_days_before': notifyDaysBefore,
    };
  }

  Future<void> deleteCalendarItem(String familyId, String id) =>
      _client.delete('/families/$familyId/plugins/calendar/items/$id');

  Future<CalendarItem> completeCalendarItem(String familyId, String id) async {
    final data = await _client
        .post('/families/$familyId/plugins/calendar/items/$id/complete');
    return CalendarItem.fromJson(data as Map<String, dynamic>);
  }

  Future<CalendarItem> reopenCalendarItem(String familyId, String id) async {
    final data = await _client
        .post('/families/$familyId/plugins/calendar/items/$id/reopen');
    return CalendarItem.fromJson(data as Map<String, dynamic>);
  }

  /// 手动提醒负责人（须已指派且未完成）。
  Future<void> remindCalendarItem(String familyId, String id) =>
      _client.post('/families/$familyId/plugins/calendar/items/$id/remind');

  // ---- 订阅管家（subscription）-------------------------------------------

  Future<List<Subscription>> subscriptions(
    String familyId, {
    bool? active,
  }) async {
    final data = await _client.get(
      '/families/$familyId/plugins/subscription/subscriptions',
      query: active != null ? {'active': active} : null,
    ) as List;
    return data
        .map((e) => Subscription.fromJson(e as Map<String, dynamic>))
        .toList();
  }

  Future<Subscription> createSubscription(
    String familyId, {
    required String name,
    required String emoji,
    required double amount,
    required String cycle,
    required DateTime nextDue,
    String? note,
    bool notifyEnabled = true,
    int notifyDaysBefore = 3,
    bool autoRecord = true,
    String accountingCategory = 'subscription',
    bool excludeFromBudget = false,
  }) async {
    final data = await _client.post(
      '/families/$familyId/plugins/subscription/subscriptions',
      body: {
        'name': name,
        'emoji': emoji,
        'amount': amount,
        'cycle': cycle,
        'next_due': _formatDate(nextDue),
        if (note != null && note.isNotEmpty) 'note': note,
        'notify_enabled': notifyEnabled,
        'notify_days_before': notifyDaysBefore,
        'auto_record': autoRecord,
        'accounting_category': accountingCategory,
        'exclude_from_budget': excludeFromBudget,
      },
    );
    return Subscription.fromJson(data as Map<String, dynamic>);
  }

  Future<Subscription> updateSubscription(
    String familyId,
    String id, {
    String? name,
    String? emoji,
    double? amount,
    String? cycle,
    DateTime? nextDue,
    String? note,
    bool? notifyEnabled,
    int? notifyDaysBefore,
    bool? autoRecord,
    String? accountingCategory,
    bool? excludeFromBudget,
    bool? active,
  }) async {
    final data = await _client.put(
      '/families/$familyId/plugins/subscription/subscriptions/$id',
      body: {
        if (name != null) 'name': name,
        if (emoji != null) 'emoji': emoji,
        if (amount != null) 'amount': amount,
        if (cycle != null) 'cycle': cycle,
        if (nextDue != null) 'next_due': _formatDate(nextDue),
        'note': (note != null && note.isNotEmpty) ? note : null,
        if (notifyEnabled != null) 'notify_enabled': notifyEnabled,
        if (notifyDaysBefore != null) 'notify_days_before': notifyDaysBefore,
        if (autoRecord != null) 'auto_record': autoRecord,
        if (accountingCategory != null)
          'accounting_category': accountingCategory,
        if (excludeFromBudget != null) 'exclude_from_budget': excludeFromBudget,
        if (active != null) 'active': active,
      },
    );
    return Subscription.fromJson(data as Map<String, dynamic>);
  }

  Future<void> deleteSubscription(String familyId, String id) => _client
      .delete('/families/$familyId/plugins/subscription/subscriptions/$id');

  // ── 到期管家插件 ────────────────────────────────────────────────────

  Future<List<ExpiryItem>> expiryItems(String familyId, {bool? active}) async {
    final data = await _client.get(
      '/families/$familyId/plugins/expiry/items',
      query: active != null ? {'active': active} : null,
    ) as List;
    return data
        .map((e) => ExpiryItem.fromJson(e as Map<String, dynamic>))
        .toList();
  }

  Future<ExpiryItem> createExpiryItem(
    String familyId, {
    required String name,
    required String emoji,
    required String kind,
    required DateTime expireOn,
    String? note,
    bool notifyEnabled = true,
    int notifyDaysBefore = 30,
  }) async {
    final data = await _client.post(
      '/families/$familyId/plugins/expiry/items',
      body: {
        'name': name,
        'emoji': emoji,
        'kind': kind,
        'expire_on': _formatDate(expireOn),
        if (note != null && note.isNotEmpty) 'note': note,
        'notify_enabled': notifyEnabled,
        'notify_days_before': notifyDaysBefore,
      },
    );
    return ExpiryItem.fromJson(data as Map<String, dynamic>);
  }

  Future<ExpiryItem> updateExpiryItem(
    String familyId,
    String id, {
    String? name,
    String? emoji,
    String? kind,
    DateTime? expireOn,
    String? note,
    bool? notifyEnabled,
    int? notifyDaysBefore,
    bool? active,
  }) async {
    final data = await _client.put(
      '/families/$familyId/plugins/expiry/items/$id',
      body: {
        if (name != null) 'name': name,
        if (emoji != null) 'emoji': emoji,
        if (kind != null) 'kind': kind,
        if (expireOn != null) 'expire_on': _formatDate(expireOn),
        'note': (note != null && note.isNotEmpty) ? note : null,
        if (notifyEnabled != null) 'notify_enabled': notifyEnabled,
        if (notifyDaysBefore != null) 'notify_days_before': notifyDaysBefore,
        if (active != null) 'active': active,
      },
    );
    return ExpiryItem.fromJson(data as Map<String, dynamic>);
  }

  Future<void> deleteExpiryItem(String familyId, String id) =>
      _client.delete('/families/$familyId/plugins/expiry/items/$id');

  // ── 植物日记插件 ────────────────────────────────────────────────────

  Future<List<Plant>> plants(String familyId) async {
    final data =
        await _client.get('/families/$familyId/plugins/plant/plants') as List;
    return data.map((e) => Plant.fromJson(e as Map<String, dynamic>)).toList();
  }

  Future<Plant> plant(String familyId, String id) async {
    final data =
        await _client.get('/families/$familyId/plugins/plant/plants/$id');
    return Plant.fromJson(data as Map<String, dynamic>);
  }

  Future<Plant> createPlant(
    String familyId, {
    required String name,
    String? species,
    String? placement,
    String? emoji,
    int? waterIntervalDays,
    int? fertIntervalDays,
  }) async {
    final data = await _client.post(
      '/families/$familyId/plugins/plant/plants',
      body: {
        'name': name,
        if (species != null && species.isNotEmpty) 'species': species,
        if (placement != null && placement.isNotEmpty) 'placement': placement,
        if (emoji != null && emoji.isNotEmpty) 'emoji': emoji,
        if (waterIntervalDays != null) 'water_interval_days': waterIntervalDays,
        if (fertIntervalDays != null) 'fert_interval_days': fertIntervalDays,
      },
    );
    return Plant.fromJson(data as Map<String, dynamic>);
  }

  /// 部分更新——任意字段可选;改动浇水/施肥周期会让后端重算下次到期日。
  Future<Plant> updatePlant(
    String familyId,
    String id, {
    String? name,
    String? species,
    String? placement,
    String? emoji,
    int? waterIntervalDays,
    int? fertIntervalDays,
  }) async {
    final body = <String, dynamic>{};
    if (name != null) body['name'] = name;
    if (species != null) body['species'] = species;
    if (placement != null) body['placement'] = placement;
    if (emoji != null) body['emoji'] = emoji;
    if (waterIntervalDays != null) {
      body['water_interval_days'] = waterIntervalDays;
    }
    if (fertIntervalDays != null) {
      body['fert_interval_days'] = fertIntervalDays;
    }
    final data = await _client.put(
      '/families/$familyId/plugins/plant/plants/$id',
      body: body,
    );
    return Plant.fromJson(data as Map<String, dynamic>);
  }

  Future<void> deletePlant(String familyId, String id) =>
      _client.delete('/families/$familyId/plugins/plant/plants/$id');

  Future<List<PlantLog>> plantLogs(String familyId, String plantId) async {
    final data = await _client
        .get('/families/$familyId/plugins/plant/plants/$plantId/logs') as List;
    return data
        .map((e) => PlantLog.fromJson(e as Map<String, dynamic>))
        .toList();
  }

  /// 新增一条养护记录（上传 1+ 张照片）。照片在请求内持久化,AI 后台一起分析。
  Future<PlantLog> createPlantLog(
    String familyId,
    String plantId, {
    required List<List<int>> photos,
    String? note,
  }) async {
    final files = <(List<int>, String)>[
      for (var i = 0; i < photos.length; i++) (photos[i], 'plant_$i.jpg'),
    ];
    final data = await _client.uploadFiles(
      '/families/$familyId/plugins/plant/plants/$plantId/logs',
      filesData: files,
      fields: (note != null && note.isNotEmpty) ? {'note': note} : null,
    );
    return PlantLog.fromJson(data as Map<String, dynamic>);
  }

  /// 删除一条养护记录(连同照片);进行中的 AI 分析会自动失效。
  Future<void> deletePlantLog(
    String familyId,
    String plantId,
    String logId,
  ) =>
      _client.delete(
        '/families/$familyId/plugins/plant/plants/$plantId/logs/$logId',
      );

  /// 重新触发某条记录的 AI 分析（失败后重试）。
  Future<PlantLog> reanalyzePlantLog(
    String familyId,
    String plantId,
    String logId,
  ) async {
    final data = await _client.post(
      '/families/$familyId/plugins/plant/plants/$plantId/logs/$logId/reanalyze',
    );
    return PlantLog.fromJson(data as Map<String, dynamic>);
  }

  /// 采纳某条记录里 AI 建议的养护周期，写到植物上并重新计算到期日。
  Future<Plant> adoptPlantSuggestion(
    String familyId,
    String plantId,
    String logId, {
    bool water = true,
    bool fert = true,
  }) async {
    final data = await _client.post(
      '/families/$familyId/plugins/plant/plants/$plantId/logs/$logId/adopt',
      body: {'water': water, 'fert': fert},
    );
    return Plant.fromJson(data as Map<String, dynamic>);
  }

  Future<PlantFamilySettings> plantSettings(String familyId) async {
    final data =
        await _client.get('/families/$familyId/plugins/plant/settings');
    return PlantFamilySettings.fromJson(data as Map<String, dynamic>);
  }

  /// 当前位置天气(和风全字段),用于植物主页天气卡片。
  Future<PlantWeather> plantWeather(String familyId) async {
    final data = await _client.get('/families/$familyId/plugins/plant/weather');
    return PlantWeather.fromJson(data as Map<String, dynamic>);
  }

  Future<PlantFamilySettings> updatePlantSettings(
    String familyId, {
    double? latitude,
    double? longitude,
    String? locationLabel,
    List<String>? placements,
  }) async {
    final body = <String, dynamic>{};
    if (latitude != null) body['latitude'] = latitude;
    if (longitude != null) body['longitude'] = longitude;
    if (locationLabel != null) body['location_label'] = locationLabel;
    if (placements != null) body['placements'] = placements;
    final data = await _client.put(
      '/families/$familyId/plugins/plant/settings',
      body: body,
    );
    return PlantFamilySettings.fromJson(data as Map<String, dynamic>);
  }

  // ── 退休倒计时插件 ──────────────────────────────────────────────────────

  Future<List<RetireAccount>> retireAccounts(String familyId) async {
    final data = await _client
        .get('/families/$familyId/plugins/retirement/accounts') as List;
    return data
        .map((e) => RetireAccount.fromJson(e as Map<String, dynamic>))
        .toList();
  }

  Future<RetireAccount> createRetireAccount(
    String familyId, {
    required String name,
    required String kind,
    required String emoji,
    required double balance,
    double monthlyIncome = 0,
    int incomeDay = 1,
  }) async {
    final data = await _client.post(
      '/families/$familyId/plugins/retirement/accounts',
      body: {
        'name': name,
        'kind': kind,
        'emoji': emoji,
        'balance': balance,
        'monthly_income': monthlyIncome,
        'income_day': incomeDay,
      },
    );
    return RetireAccount.fromJson(data as Map<String, dynamic>);
  }

  /// 编辑页一次性提交完整状态，故全量发送。
  Future<RetireAccount> updateRetireAccount(
    String familyId,
    String id, {
    required String name,
    required String kind,
    required String emoji,
    required double balance,
    required double monthlyIncome,
    required int incomeDay,
  }) async {
    final data = await _client.put(
      '/families/$familyId/plugins/retirement/accounts/$id',
      body: {
        'name': name,
        'kind': kind,
        'emoji': emoji,
        'balance': balance,
        'monthly_income': monthlyIncome,
        'income_day': incomeDay,
      },
    );
    return RetireAccount.fromJson(data as Map<String, dynamic>);
  }

  Future<void> deleteRetireAccount(String familyId, String id) =>
      _client.delete('/families/$familyId/plugins/retirement/accounts/$id');

  Future<List<RetireDebt>> retireDebts(String familyId) async {
    final data = await _client
        .get('/families/$familyId/plugins/retirement/debts') as List;
    return data
        .map((e) => RetireDebt.fromJson(e as Map<String, dynamic>))
        .toList();
  }

  Future<RetireDebt> createRetireDebt(
    String familyId, {
    required String name,
    required String kind,
    required String emoji,
    required double balance,
    required double monthlyPayment,
    int paymentDay = 1,
    String? fromAccountId,
  }) async {
    final data = await _client.post(
      '/families/$familyId/plugins/retirement/debts',
      body: {
        'name': name,
        'kind': kind,
        'emoji': emoji,
        'balance': balance,
        'monthly_payment': monthlyPayment,
        'payment_day': paymentDay,
        if (fromAccountId != null) 'from_account_id': fromAccountId,
      },
    );
    return RetireDebt.fromJson(data as Map<String, dynamic>);
  }

  /// 编辑页一次性提交完整状态；[fromAccountId] 为 null 表示清除关联账户。
  Future<RetireDebt> updateRetireDebt(
    String familyId,
    String id, {
    required String name,
    required String kind,
    required String emoji,
    required double balance,
    required double monthlyPayment,
    required int paymentDay,
    String? fromAccountId,
    bool? active,
  }) async {
    final data = await _client.put(
      '/families/$familyId/plugins/retirement/debts/$id',
      body: {
        'name': name,
        'kind': kind,
        'emoji': emoji,
        'balance': balance,
        'monthly_payment': monthlyPayment,
        'payment_day': paymentDay,
        'from_account_id': fromAccountId,
        if (active != null) 'active': active,
      },
    );
    return RetireDebt.fromJson(data as Map<String, dynamic>);
  }

  Future<void> deleteRetireDebt(String familyId, String id) =>
      _client.delete('/families/$familyId/plugins/retirement/debts/$id');

  Future<RetirePlan> retirePlan(String familyId) async {
    final data =
        await _client.get('/families/$familyId/plugins/retirement/plan');
    return RetirePlan.fromJson(data as Map<String, dynamic>);
  }

  /// 仅传需要变更的字段；[clearRetireDate] 为 true 时显式把退休日期清空。
  Future<RetirePlan> updateRetirePlan(
    String familyId, {
    DateTime? retireDate,
    bool clearRetireDate = false,
    double? savingsGoal,
    String? goalBasis,
    String? surplusBasis,
  }) async {
    final body = <String, dynamic>{};
    if (clearRetireDate) {
      body['retire_date'] = null;
    } else if (retireDate != null) {
      body['retire_date'] = _formatDate(retireDate);
    }
    if (savingsGoal != null) body['savings_goal'] = savingsGoal;
    if (goalBasis != null) body['goal_basis'] = goalBasis;
    if (surplusBasis != null) body['surplus_basis'] = surplusBasis;
    final data = await _client.put(
      '/families/$familyId/plugins/retirement/plan',
      body: body,
    );
    return RetirePlan.fromJson(data as Map<String, dynamic>);
  }

  Future<RetireDashboard> retireDashboard(String familyId) async {
    final data =
        await _client.get('/families/$familyId/plugins/retirement/dashboard');
    return RetireDashboard.fromJson(data as Map<String, dynamic>);
  }

  Future<List<RetireLedgerEntry>> retireLedger(
    String familyId, {
    int limit = 100,
  }) async {
    final data = await _client.get(
      '/families/$familyId/plugins/retirement/ledger',
      query: {'limit': limit},
    ) as List;
    return data
        .map((e) => RetireLedgerEntry.fromJson(e as Map<String, dynamic>))
        .toList();
  }

  // ── 核心 Pet 与宠物日常 ─────────────────────────────────────

  Future<List<Pet>> pets(String familyId) async {
    final data = await _client.get('/families/$familyId/pets') as List;
    return data.map((e) => Pet.fromJson(e as Map<String, dynamic>)).toList();
  }

  Future<Pet> pet(String familyId, String petId) async => Pet.fromJson(
        await _client.get('/families/$familyId/pets/$petId')
            as Map<String, dynamic>,
      );

  Future<Pet> createPet(
    String familyId, {
    required String name,
    String emoji = '🐾',
    String? species,
    String? breed,
    String? sex,
    DateTime? birthday,
    bool birthdayEstimated = false,
    DateTime? arrivalDate,
    bool? neutered,
    String? notes,
  }) async {
    final data = await _client.post(
      '/families/$familyId/pets',
      body: {
        'name': name,
        'emoji': emoji,
        if (species != null && species.isNotEmpty) 'species': species,
        if (breed != null && breed.isNotEmpty) 'breed': breed,
        if (sex != null && sex.isNotEmpty) 'sex': sex,
        if (birthday != null) 'birthday': _formatDate(birthday),
        'birthday_estimated': birthdayEstimated,
        if (arrivalDate != null) 'arrival_date': _formatDate(arrivalDate),
        if (neutered != null) 'neutered': neutered,
        if (notes != null && notes.isNotEmpty) 'notes': notes,
      },
    );
    return Pet.fromJson(data as Map<String, dynamic>);
  }

  Future<Pet> updatePet(
    String familyId,
    String petId, {
    String? name,
    String? emoji,
    String? species,
    String? breed,
    String? sex,
    DateTime? birthday,
    bool? birthdayEstimated,
    DateTime? arrivalDate,
    bool? neutered,
    String? notes,
  }) async {
    final data = await _client.patch(
      '/families/$familyId/pets/$petId',
      body: {
        if (name != null) 'name': name,
        if (emoji != null) 'emoji': emoji,
        if (species != null) 'species': species,
        if (breed != null) 'breed': breed,
        if (sex != null) 'sex': sex,
        if (birthday != null) 'birthday': _formatDate(birthday),
        if (birthdayEstimated != null) 'birthday_estimated': birthdayEstimated,
        if (arrivalDate != null) 'arrival_date': _formatDate(arrivalDate),
        if (neutered != null) 'neutered': neutered,
        if (notes != null) 'notes': notes,
      },
    );
    return Pet.fromJson(data as Map<String, dynamic>);
  }

  Future<Pet> archivePet(String familyId, String petId) async => Pet.fromJson(
        await _client.delete('/families/$familyId/pets/$petId')
            as Map<String, dynamic>,
      );

  Future<Pet> uploadPetPhoto(
    String familyId,
    String petId, {
    required List<int> bytes,
  }) async =>
      Pet.fromJson(
        await _client.uploadFile(
          '/families/$familyId/pets/$petId/photo',
          bytes: bytes,
          filename: 'pet.jpg',
        ) as Map<String, dynamic>,
      );

  Future<Pet> deletePetPhoto(String familyId, String petId) async =>
      Pet.fromJson(
        await _client.delete('/families/$familyId/pets/$petId/photo')
            as Map<String, dynamic>,
      );

  Future<List<PetListItem>> petDailyPets(String familyId) async {
    final data =
        await _client.get('/families/$familyId/plugins/pet/pets') as List;
    return data
        .map((e) => PetListItem.fromJson(e as Map<String, dynamic>))
        .toList();
  }

  Future<PetDashboard> petDashboard(String familyId, String petId) async =>
      PetDashboard.fromJson(
        await _client.get('/families/$familyId/plugins/pet/pets/$petId')
            as Map<String, dynamic>,
      );

  Future<List<PetRecordType>> petRecordTypes(
    String familyId, {
    bool includeArchived = false,
  }) async {
    final data = await _client.get(
      '/families/$familyId/plugins/pet/record-types',
      query: {'include_archived': includeArchived},
    ) as List;
    return data
        .map((e) => PetRecordType.fromJson(e as Map<String, dynamic>))
        .toList();
  }

  Future<PetRecordType> createPetRecordType(
    String familyId, {
    required String name,
    required String emoji,
    String dataKind = 'general',
  }) async =>
      PetRecordType.fromJson(
        await _client.post(
          '/families/$familyId/plugins/pet/record-types',
          body: {'name': name, 'emoji': emoji, 'data_kind': dataKind},
        ) as Map<String, dynamic>,
      );

  Future<PetRecordType> updatePetRecordType(
    String familyId,
    String typeId, {
    String? name,
    String? emoji,
    String? dataKind,
    bool? archived,
  }) async =>
      PetRecordType.fromJson(
        await _client.patch(
          '/families/$familyId/plugins/pet/record-types/$typeId',
          body: {
            if (name != null) 'name': name,
            if (emoji != null) 'emoji': emoji,
            if (dataKind != null) 'data_kind': dataKind,
            if (archived != null) 'archived': archived,
          },
        ) as Map<String, dynamic>,
      );

  Future<List<PetRecordType>> reorderPetRecordTypes(
    String familyId,
    List<String> ids,
  ) async {
    final data = await _client.put(
      '/families/$familyId/plugins/pet/record-types/order',
      body: {'ids': ids},
    ) as List;
    return data
        .map((e) => PetRecordType.fromJson(e as Map<String, dynamic>))
        .toList();
  }

  Future<List<PetCarePlan>> petPlans(
    String familyId,
    String petId, {
    bool? active,
  }) async {
    final data = await _client.get(
      '/families/$familyId/plugins/pet/pets/$petId/plans',
      query: {if (active != null) 'active': active},
    ) as List;
    return data
        .map((e) => PetCarePlan.fromJson(e as Map<String, dynamic>))
        .toList();
  }

  Future<PetCarePlan> savePetPlan(
    String familyId,
    String petId, {
    String? planId,
    required String recordTypeId,
    required String name,
    String? note,
    required String recurrenceUnit,
    required int recurrenceInterval,
    required DateTime nextDueDate,
    bool active = true,
  }) async {
    final body = {
      'record_type_id': recordTypeId,
      'name': name,
      if (note != null) 'note': note,
      'recurrence_unit': recurrenceUnit,
      'recurrence_interval': recurrenceInterval,
      'next_due_date': _formatDate(nextDueDate),
      if (planId != null) 'active': active,
    };
    final path = '/families/$familyId/plugins/pet/pets/$petId/plans'
        '${planId == null ? '' : '/$planId'}';
    final data = planId == null
        ? await _client.post(path, body: body)
        : await _client.patch(path, body: body);
    return PetCarePlan.fromJson(data as Map<String, dynamic>);
  }

  Future<void> deletePetPlan(
    String familyId,
    String petId,
    String planId,
  ) =>
      _client.delete(
        '/families/$familyId/plugins/pet/pets/$petId/plans/$planId',
      );

  Future<PetRecord> createPetRecord(
    String familyId,
    String petId, {
    required String recordTypeId,
    required String name,
    required DateTime occurredOn,
    String? note,
    double? weightKg,
    DateTime? nextDueDate,
    String recurrenceUnit = 'none',
    int recurrenceInterval = 1,
  }) async {
    final data = await _client.post(
      '/families/$familyId/plugins/pet/pets/$petId/records',
      body: {
        'record_type_id': recordTypeId,
        'name': name,
        'occurred_on': _formatDate(occurredOn),
        if (note != null && note.isNotEmpty) 'note': note,
        if (weightKg != null) 'weight_kg': weightKg,
        if (nextDueDate != null)
          'follow_up': {
            'recurrence_unit': recurrenceUnit,
            'recurrence_interval': recurrenceInterval,
            'next_due_date': _formatDate(nextDueDate),
          },
      },
    );
    return PetRecord.fromJson(data as Map<String, dynamic>);
  }

  Future<PetRecord> updatePetRecord(
    String familyId,
    String petId,
    String recordId, {
    required String recordTypeId,
    required String name,
    required DateTime occurredOn,
    String? note,
    double? weightKg,
    DateTime? nextDueDate,
  }) async {
    final data = await _client.patch(
      '/families/$familyId/plugins/pet/pets/$petId/records/$recordId',
      body: {
        'record_type_id': recordTypeId,
        'name': name,
        'occurred_on': _formatDate(occurredOn),
        'note': note,
        'weight_kg': weightKg,
        'next_due_date': nextDueDate == null ? null : _formatDate(nextDueDate),
      },
    );
    return PetRecord.fromJson(data as Map<String, dynamic>);
  }

  Future<PetRecordPage> petRecords(
    String familyId,
    String petId, {
    String? cursor,
    int limit = 20,
  }) async {
    final page = await _client.getWithMeta(
      '/families/$familyId/plugins/pet/pets/$petId/records',
      query: {'limit': limit, if (cursor != null) 'cursor': cursor},
    );
    return PetRecordPage(
      items: (page.data as List)
          .map((e) => PetRecord.fromJson(e as Map<String, dynamic>))
          .toList(),
      cursor: page.meta?['cursor'] as String?,
      total: (page.meta?['total'] as num?)?.toInt() ?? 0,
    );
  }

  Future<void> deletePetRecord(
    String familyId,
    String petId,
    String recordId,
  ) =>
      _client.delete(
        '/families/$familyId/plugins/pet/pets/$petId/records/$recordId',
      );

  Future<PetRecord> completePetPlan(
    String familyId,
    String petId,
    PetCarePlan plan, {
    DateTime? occurredOn,
    String? note,
    double? weightKg,
    DateTime? nextDueDateOverride,
  }) async {
    final data = await _client.post(
      '/families/$familyId/plugins/pet/pets/$petId/plans/${plan.id}/completions',
      body: {
        if (occurredOn != null) 'occurred_on': _formatDate(occurredOn),
        if (note != null) 'note': note,
        if (weightKg != null) 'weight_kg': weightKg,
        if (nextDueDateOverride != null)
          'next_due_date_override': _formatDate(nextDueDateOverride),
        if (plan.nextDueDate != null)
          'scheduled_due_date': _formatDate(plan.nextDueDate!),
      },
    );
    return PetRecord.fromJson(data as Map<String, dynamic>);
  }

  Future<PetAttachment> uploadPetRecordAttachment(
    String familyId,
    String recordId, {
    required List<int> bytes,
    String filename = 'attachment.jpg',
  }) async =>
      PetAttachment.fromJson(
        await _client.uploadFile(
          '/families/$familyId/plugins/pet/records/$recordId/attachments',
          bytes: bytes,
          filename: filename,
        ) as Map<String, dynamic>,
      );

  Future<void> deletePetRecordAttachment(
    String familyId,
    String recordId,
    String attachmentId,
  ) =>
      _client.delete(
        '/families/$familyId/plugins/pet/records/$recordId/attachments/$attachmentId',
      );

  // ── 家庭理财（wealth）────────────────────────────────────────────────────

  Future<WealthDashboard> wealthDashboard(String familyId) async =>
      WealthDashboard.fromJson(
        await _client.get('/families/$familyId/plugins/wealth/dashboard')
            as Map<String, dynamic>,
      );

  Future<WealthConfig> wealthConfig(String familyId) async =>
      WealthConfig.fromJson(
        await _client.get('/families/$familyId/plugins/wealth/config')
            as Map<String, dynamic>,
      );

  Future<WealthConfig> updateWealthConfig(
    String familyId, {
    double? emergencyFundTarget,
    int? livingExpenseMonths,
    double? monthlyInvestRatio,
    double? rebalanceDriftPct,
    double? qdiiMaxPremiumPct,
    List<WealthBucketTarget>? targetAllocations,
    WealthValuationThresholds? valuationThresholds,
  }) async {
    final data = await _client.put(
      '/families/$familyId/plugins/wealth/config',
      body: {
        if (emergencyFundTarget != null)
          'emergency_fund_target': emergencyFundTarget,
        if (livingExpenseMonths != null)
          'living_expense_months': livingExpenseMonths,
        if (monthlyInvestRatio != null)
          'monthly_invest_ratio': monthlyInvestRatio,
        if (rebalanceDriftPct != null)
          'rebalance_drift_pct': rebalanceDriftPct,
        if (qdiiMaxPremiumPct != null)
          'qdii_max_premium_pct': qdiiMaxPremiumPct,
        if (targetAllocations != null)
          'target_allocations':
              targetAllocations.map((b) => b.toJson()).toList(),
        if (valuationThresholds != null)
          'valuation_thresholds': valuationThresholds.toJson(),
      },
    );
    return WealthConfig.fromJson(data as Map<String, dynamic>);
  }

  Future<List<WealthHolding>> wealthHoldings(String familyId) async {
    final data =
        await _client.get('/families/$familyId/plugins/wealth/holdings')
            as List;
    return data
        .map((e) => WealthHolding.fromJson(e as Map<String, dynamic>))
        .toList();
  }

  Future<WealthHolding> createWealthHolding(
    String familyId, {
    required String name,
    String? code,
    required String channel,
    required String shareClass,
    required String bucket,
    String? ownerLabel,
    required double marketValue,
    required double holdingPnl,
    double? shares,
    double? unitCost,
    double? currentPrice,
    String? exitTargetNote,
    bool autoDcaActive = false,
    double? takeProfitPct,
    double? stopLossPct,
    String fundamentalStatus = 'healthy',
    String? fundamentalNote,
  }) async {
    final data = await _client.post(
      '/families/$familyId/plugins/wealth/holdings',
      body: {
        'name': name,
        if (code != null && code.isNotEmpty) 'code': code,
        'channel': channel,
        'share_class': shareClass,
        'bucket': bucket,
        if (ownerLabel != null && ownerLabel.isNotEmpty)
          'owner_label': ownerLabel,
        'market_value': marketValue,
        'holding_pnl': holdingPnl,
        if (shares != null) 'shares': shares,
        if (unitCost != null) 'unit_cost': unitCost,
        if (currentPrice != null) 'current_price': currentPrice,
        if (exitTargetNote != null && exitTargetNote.isNotEmpty)
          'exit_target_note': exitTargetNote,
        'auto_dca_active': autoDcaActive,
        if (takeProfitPct != null) 'take_profit_pct': takeProfitPct,
        if (stopLossPct != null) 'stop_loss_pct': stopLossPct,
        'fundamental_status': fundamentalStatus,
        if (fundamentalNote != null && fundamentalNote.isNotEmpty)
          'fundamental_note': fundamentalNote,
      },
    );
    return WealthHolding.fromJson(data as Map<String, dynamic>);
  }

  Future<WealthHolding> updateWealthHolding(
    String familyId,
    String id, {
    required String name,
    String? code,
    required String channel,
    required String shareClass,
    required String bucket,
    String? ownerLabel,
    required double marketValue,
    required double holdingPnl,
    double? shares,
    double? unitCost,
    double? currentPrice,
    String? exitTargetNote,
    required bool autoDcaActive,
    double? takeProfitPct,
    double? stopLossPct,
    String? fundamentalStatus,
    String? fundamentalNote,
  }) async {
    final data = await _client.put(
      '/families/$familyId/plugins/wealth/holdings/$id',
      body: {
        'name': name,
        'code': code,
        'channel': channel,
        'share_class': shareClass,
        'bucket': bucket,
        'owner_label': ownerLabel,
        'market_value': marketValue,
        'holding_pnl': holdingPnl,
        'shares': shares,
        'unit_cost': unitCost,
        'current_price': currentPrice,
        'exit_target_note': exitTargetNote,
        'auto_dca_active': autoDcaActive,
        'take_profit_pct': takeProfitPct,
        'stop_loss_pct': stopLossPct,
        if (fundamentalStatus != null) 'fundamental_status': fundamentalStatus,
        'fundamental_note': fundamentalNote,
      },
    );
    return WealthHolding.fromJson(data as Map<String, dynamic>);
  }

  Future<void> deleteWealthHolding(String familyId, String id) =>
      _client.delete('/families/$familyId/plugins/wealth/holdings/$id');

  Future<WealthHoldingScanResult> scanWealthHoldings(
    String familyId, {
    required List<List<int>> images,
  }) async {
    final filesData = [
      for (var i = 0; i < images.length; i++)
        (images[i], 'holding_${i + 1}.jpg'),
    ];
    final data = await _client.uploadFiles(
      '/families/$familyId/plugins/wealth/holdings/scan',
      filesData: filesData,
      field: 'files',
      timeout: const Duration(seconds: 150),
    );
    return WealthHoldingScanResult.fromJson(data as Map<String, dynamic>);
  }

  Future<WealthBatchUpsertResult> batchUpsertWealthHoldings(
    String familyId,
    List<WealthHoldingScanDraft> drafts,
  ) async {
    final data = await _client.post(
      '/families/$familyId/plugins/wealth/holdings/batch-upsert',
      body: {'items': drafts.map((d) => d.toUpsertJson()).toList()},
    );
    return WealthBatchUpsertResult.fromJson(data as Map<String, dynamic>);
  }

  Future<List<WealthWatchItem>> wealthWatchlist(String familyId) async {
    final data =
        await _client.get('/families/$familyId/plugins/wealth/watchlist')
            as List;
    return data
        .map((e) => WealthWatchItem.fromJson(e as Map<String, dynamic>))
        .toList();
  }

  Future<WealthWatchItem> createWealthWatchItem(
    String familyId, {
    required String code,
    required String name,
    required String bucket,
    required String valuationKind,
    String? indexCode,
    double? pe,
    double? pePercentile10y,
    double? pb,
    double? pbPercentile10y,
    double? dividendYield,
    double? erpPercentile10y,
    double? qdiiPremiumPct,
  }) async {
    final data = await _client.post(
      '/families/$familyId/plugins/wealth/watchlist',
      body: {
        'code': code,
        'name': name,
        'bucket': bucket,
        'valuation_kind': valuationKind,
        if (indexCode != null && indexCode.isNotEmpty) 'index_code': indexCode,
        if (pe != null) 'pe': pe,
        if (pePercentile10y != null) 'pe_percentile_10y': pePercentile10y,
        if (pb != null) 'pb': pb,
        if (pbPercentile10y != null) 'pb_percentile_10y': pbPercentile10y,
        if (dividendYield != null) 'dividend_yield': dividendYield,
        if (erpPercentile10y != null) 'erp_percentile_10y': erpPercentile10y,
        if (qdiiPremiumPct != null) 'qdii_premium_pct': qdiiPremiumPct,
      },
    );
    return WealthWatchItem.fromJson(data as Map<String, dynamic>);
  }

  Future<WealthWatchItem> updateWealthWatchItem(
    String familyId,
    String id, {
    String? name,
    String? bucket,
    String? valuationKind,
    double? pe,
    double? pePercentile10y,
    double? pb,
    double? pbPercentile10y,
    double? dividendYield,
    double? erpPercentile10y,
    double? ma250DeviationPct,
    double? qdiiPremiumPct,
  }) async {
    final data = await _client.put(
      '/families/$familyId/plugins/wealth/watchlist/$id',
      body: {
        if (name != null) 'name': name,
        if (bucket != null) 'bucket': bucket,
        if (valuationKind != null) 'valuation_kind': valuationKind,
        if (pe != null) 'pe': pe,
        if (pePercentile10y != null) 'pe_percentile_10y': pePercentile10y,
        if (pb != null) 'pb': pb,
        if (pbPercentile10y != null) 'pb_percentile_10y': pbPercentile10y,
        if (dividendYield != null) 'dividend_yield': dividendYield,
        if (erpPercentile10y != null) 'erp_percentile_10y': erpPercentile10y,
        if (ma250DeviationPct != null)
          'ma250_deviation_pct': ma250DeviationPct,
        if (qdiiPremiumPct != null) 'qdii_premium_pct': qdiiPremiumPct,
        'data_source': 'manual',
      },
    );
    return WealthWatchItem.fromJson(data as Map<String, dynamic>);
  }

  Future<void> deleteWealthWatchItem(String familyId, String id) =>
      _client.delete('/families/$familyId/plugins/wealth/watchlist/$id');

  Future<List<WealthWatchItem>> refreshWealthWatchlist(String familyId) async {
    final data = await _client.post(
      '/families/$familyId/plugins/wealth/watchlist/refresh',
      timeout: const Duration(seconds: 45),
    ) as List;
    return data
        .map((e) => WealthWatchItem.fromJson(e as Map<String, dynamic>))
        .toList();
  }

  Future<List<WealthBriefing>> wealthBriefings(
    String familyId, {
    int limit = 30,
  }) async {
    final data = await _client.get(
      '/families/$familyId/plugins/wealth/briefings',
      query: {'limit': limit},
    ) as List;
    return data
        .map((e) => WealthBriefing.fromJson(e as Map<String, dynamic>))
        .toList();
  }

  Future<WealthBriefing> generateWealthBriefing(String familyId) async =>
      WealthBriefing.fromJson(
        await _client.post(
          '/families/$familyId/plugins/wealth/briefings/generate',
          timeout: const Duration(seconds: 150),
        ) as Map<String, dynamic>,
      );

  Future<void> deleteWealthBriefing(String familyId, String id) =>
      _client.delete('/families/$familyId/plugins/wealth/briefings/$id');

  Future<List<WealthDecision>> wealthDecisions(
    String familyId, {
    int limit = 60,
  }) async {
    final data = await _client.get(
      '/families/$familyId/plugins/wealth/decisions',
      query: {'limit': limit},
    ) as List;
    return data
        .map((e) => WealthDecision.fromJson(e as Map<String, dynamic>))
        .toList();
  }

  Future<WealthDecision> createWealthDecision(
    String familyId, {
    String? briefingId,
    String? holdingId,
    required String actionType,
    required String targetName,
    required double amount,
    required String rationale,
    String? snapshotSignal,
  }) async {
    final data = await _client.post(
      '/families/$familyId/plugins/wealth/decisions',
      body: {
        if (briefingId != null) 'briefing_id': briefingId,
        if (holdingId != null) 'holding_id': holdingId,
        'action_type': actionType,
        'target_name': targetName,
        'amount': amount,
        'rationale': rationale,
        if (snapshotSignal != null) 'snapshot_signal': snapshotSignal,
      },
    );
    return WealthDecision.fromJson(data as Map<String, dynamic>);
  }

  Future<void> deleteWealthDecision(String familyId, String id) =>
      _client.delete('/families/$familyId/plugins/wealth/decisions/$id');

  static String _formatDate(DateTime d) =>
      '${d.year.toString().padLeft(4, '0')}-'
      '${d.month.toString().padLeft(2, '0')}-'
      '${d.day.toString().padLeft(2, '0')}';
}
