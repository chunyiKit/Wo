import 'dart:async';
import 'dart:io';
import 'dart:ui' as ui;

import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter/services.dart';
import 'package:gal/gal.dart';
import 'package:path_provider/path_provider.dart';
import 'package:qr_flutter/qr_flutter.dart';

import '../../../data/api_client.dart';
import '../../../data/models.dart';
import '../../../data/wo_session.dart';
import '../../../theme/wo_tokens.dart';
import '../../../widgets/wo_card.dart';

/// 弹出「分享全部菜谱」底部弹层。
///
/// 打开即开启（或复用当前已开启的）永久 H5 分享链接与二维码，支持：
/// - 单独复制分享链接
/// - 将二维码海报卡片保存到系统相册
/// - 一键关闭分享（旧二维码与链接立即失效）
Future<void> showRecipeShareSheet(
  BuildContext context, {
  required int recipeCount,
}) {
  return showWoModalBottomSheet<void>(
    context: context,
    isScrollControlled: true,
    builder: (_) => _RecipeShareSheet(recipeCount: recipeCount),
  );
}

class _RecipeShareSheet extends StatefulWidget {
  const _RecipeShareSheet({required this.recipeCount});

  final int recipeCount;

  @override
  State<_RecipeShareSheet> createState() => _RecipeShareSheetState();
}

class _RecipeShareSheetState extends State<_RecipeShareSheet> {
  final GlobalKey _posterKey = GlobalKey();

  RecipeShare? _share;
  bool _loading = true;
  bool _busy = false;
  bool _savingImage = false;
  String? _error;
  String? _feedback;
  bool _feedbackIsError = false;
  Timer? _feedbackTimer;
  bool _initialized = false;

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    if (!_initialized) {
      _initialized = true;
      _enableShare();
    }
  }

  @override
  void dispose() {
    _feedbackTimer?.cancel();
    super.dispose();
  }

  void _showFeedback(String message, {bool isError = false}) {
    _feedbackTimer?.cancel();
    if (!mounted) return;
    setState(() {
      _feedback = message;
      _feedbackIsError = isError;
    });
    _feedbackTimer = Timer(const Duration(seconds: 3), () {
      if (mounted) setState(() => _feedback = null);
    });
  }

  String _errorMessage(Object error) => switch (error) {
        ApiException e => e.message,
        NetworkException e => e.message,
        _ => '操作失败，请稍后重试',
      };

  Future<void> _enableShare() async {
    final familyId = WoScope.of(context).currentFamilyId;
    if (familyId == null) {
      setState(() {
        _loading = false;
        _error = '还没有加入家庭';
      });
      return;
    }
    setState(() {
      _loading = _share == null;
      _busy = true;
      _error = null;
    });
    try {
      final share = await WoScope.api(context).enableRecipeShare(familyId);
      if (!mounted) return;
      setState(() {
        _share = share;
        _loading = false;
        _busy = false;
      });
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _loading = false;
        _busy = false;
        if (_share == null) {
          _error = _errorMessage(e);
        }
      });
      if (_share != null) {
        _showFeedback(_errorMessage(e), isError: true);
      }
    }
  }

  Future<void> _confirmDisable() async {
    final confirmed = await showWoDialog<bool>(
      context: context,
      builder: (ctx) => WoAlertDialog(
        title: const Text('关闭菜谱分享'),
        content: const Text(
          '关闭后，之前发出的二维码和链接将立即失效；下次重新开启会生成新的二维码。',
        ),
        actions: [
          WoTextButton(
            onPressed: () => Navigator.of(ctx).pop(false),
            child: const Text('取消'),
          ),
          WoTextButton(
            onPressed: () => Navigator.of(ctx).pop(true),
            child: const Text('关闭分享'),
          ),
        ],
      ),
    );
    if (confirmed != true || !mounted) return;
    final familyId = WoScope.of(context).currentFamilyId;
    if (familyId == null) return;

    setState(() => _busy = true);
    try {
      final share = await WoScope.api(context).disableRecipeShare(familyId);
      if (!mounted) return;
      setState(() {
        _share = share;
        _busy = false;
      });
      _showFeedback('已关闭分享，旧链接立即失效');
    } catch (e) {
      if (!mounted) return;
      setState(() => _busy = false);
      _showFeedback(_errorMessage(e), isError: true);
    }
  }

  Future<void> _copyLink() async {
    final url = _share?.shareUrl;
    if (url == null || url.isEmpty) return;
    await Clipboard.setData(ClipboardData(text: url));
    _showFeedback('已复制分享链接');
  }

  Future<void> _savePosterToGallery() async {
    if (_savingImage) return;
    setState(() => _savingImage = true);
    try {
      final hasAccess = await Gal.hasAccess(toAlbum: true) ||
          await Gal.requestAccess(toAlbum: true);
      if (!hasAccess) {
        _showFeedback('需要相册权限才能保存二维码', isError: true);
        return;
      }

      // 确保二维码帧已完成绘制。
      await WidgetsBinding.instance.endOfFrame;
      final boundary = _posterKey.currentContext?.findRenderObject()
          as RenderRepaintBoundary?;
      if (boundary == null) {
        _showFeedback('生成图片失败，请重试', isError: true);
        return;
      }

      final image = await boundary.toImage(pixelRatio: 3.0);
      final byteData = await image.toByteData(format: ui.ImageByteFormat.png);
      image.dispose();
      if (byteData == null) {
        _showFeedback('导出图片失败，请重试', isError: true);
        return;
      }

      final tmpDir = await getTemporaryDirectory();
      final stamp = DateTime.now().millisecondsSinceEpoch;
      final file = File('${tmpDir.path}/wo-recipe-menu-$stamp.png');
      await file.writeAsBytes(byteData.buffer.asUint8List(), flush: true);
      try {
        await Gal.putImage(file.path, album: '窝');
        _showFeedback('已保存二维码到相册');
      } finally {
        try {
          if (await file.exists()) await file.delete();
        } catch (_) {}
      }
    } on GalException catch (e) {
      _showFeedback('保存失败：${e.type.message}', isError: true);
    } catch (_) {
      _showFeedback('保存失败，请重试', isError: true);
    } finally {
      if (mounted) setState(() => _savingImage = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final wo = context.wo;
    final t = Theme.of(context).textTheme;

    return SafeArea(
      child: ConstrainedBox(
        constraints: BoxConstraints(
          maxHeight: MediaQuery.of(context).size.height * 0.88,
        ),
        child: SingleChildScrollView(
          padding: const EdgeInsets.fromLTRB(
            WoTokens.space5,
            WoTokens.space4,
            WoTokens.space5,
            WoTokens.space5,
          ),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              Row(
                children: [
                  Text(
                    '分享全部菜谱',
                    style: t.titleMedium?.copyWith(fontWeight: FontWeight.w700),
                  ),
                  const Spacer(),
                  WoIconButton(
                    tooltip: '关闭',
                    icon: const Icon(Icons.close),
                    onPressed: () => Navigator.of(context).pop(),
                  ),
                ],
              ),
              if (_feedback != null) ...[
                const SizedBox(height: WoTokens.space2),
                Container(
                  padding: const EdgeInsets.symmetric(
                    horizontal: WoTokens.space3,
                    vertical: WoTokens.space2,
                  ),
                  decoration: BoxDecoration(
                    color: _feedbackIsError
                        ? wo.danger.withValues(alpha: 0.12)
                        : wo.accentSoft,
                    borderRadius: BorderRadius.circular(12),
                  ),
                  child: Text(
                    _feedback!,
                    style: t.bodySmall?.copyWith(
                      color: _feedbackIsError ? wo.danger : wo.accentDeep,
                      fontWeight: FontWeight.w600,
                    ),
                    textAlign: TextAlign.center,
                  ),
                ),
              ],
              const SizedBox(height: WoTokens.space3),
              if (_loading)
                const Padding(
                  padding: EdgeInsets.symmetric(vertical: 48),
                  child: Center(child: WoProgressIndicator()),
                )
              else if (_error != null)
                _buildError(t, wo)
              else if (_share != null &&
                  _share!.enabled &&
                  _share!.shareUrl != null)
                _buildEnabled(t, wo, _share!.shareUrl!)
              else
                _buildDisabled(t, wo),
            ],
          ),
        ),
      ),
    );
  }

  Widget _buildError(TextTheme t, WoColors wo) {
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: WoTokens.space6),
      child: Column(
        children: [
          Icon(Icons.error_outline, size: 36, color: wo.fgDim),
          const SizedBox(height: WoTokens.space3),
          Text(
            _error ?? '加载失败',
            style: t.bodyMedium?.copyWith(color: wo.fgMid),
            textAlign: TextAlign.center,
          ),
          const SizedBox(height: WoTokens.space4),
          WoFilledButton(onPressed: _enableShare, child: const Text('重试')),
        ],
      ),
    );
  }

  Widget _buildEnabled(TextTheme t, WoColors wo, String shareUrl) {
    final countHint = widget.recipeCount > 0
        ? '共 ${widget.recipeCount} 道家常菜 · 扫码点餐'
        : '家庭菜谱 · 扫码点餐';

    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        // 可导出到相册的独立浅色二维码卡片（浅色暖纸底保证扫码对比度）。
        Center(
          child: RepaintBoundary(
            key: _posterKey,
            child: Container(
              width: 280,
              padding: const EdgeInsets.fromLTRB(24, 24, 24, 20),
              decoration: BoxDecoration(
                color: WoTokens.lightBg,
                borderRadius: BorderRadius.circular(24),
                border: Border.all(color: WoTokens.lightHairline),
              ),
              child: Column(
                mainAxisSize: MainAxisSize.min,
                children: [
                  const Text(
                    '🍳 家庭菜单',
                    style: TextStyle(
                      fontSize: 20,
                      fontWeight: FontWeight.w800,
                      color: WoTokens.lightFg,
                      letterSpacing: 0.2,
                    ),
                  ),
                  const SizedBox(height: 4),
                  Text(
                    countHint,
                    style: const TextStyle(
                      fontSize: 12,
                      fontWeight: FontWeight.w500,
                      color: WoTokens.lightFgMid,
                    ),
                  ),
                  const SizedBox(height: 16),
                  Container(
                    padding: const EdgeInsets.all(14),
                    decoration: BoxDecoration(
                      color: Colors.white,
                      borderRadius: BorderRadius.circular(18),
                      border: Border.all(color: WoTokens.lightHairline),
                    ),
                    child: QrImageView(
                      data: shareUrl,
                      size: 184,
                      padding: EdgeInsets.zero,
                      backgroundColor: Colors.white,
                      eyeStyle: const QrEyeStyle(
                        eyeShape: QrEyeShape.square,
                        color: WoTokens.lightFg,
                      ),
                      dataModuleStyle: const QrDataModuleStyle(
                        dataModuleShape: QrDataModuleShape.square,
                        color: WoTokens.lightFg,
                      ),
                    ),
                  ),
                  const SizedBox(height: 14),
                  const Text(
                    '手机扫码浏览菜谱并点餐',
                    style: TextStyle(
                      fontSize: 13,
                      fontWeight: FontWeight.w600,
                      color: WoTokens.accentDeep,
                    ),
                  ),
                ],
              ),
            ),
          ),
        ),
        const SizedBox(height: WoTokens.space4),
        // 分享链接 + 独立复制按钮。
        WoCard(
          padding: const EdgeInsets.symmetric(
            horizontal: WoTokens.space3,
            vertical: WoTokens.space2,
          ),
          child: Row(
            children: [
              Expanded(
                child: SelectableText(
                  shareUrl,
                  style: t.bodySmall?.copyWith(color: wo.fgMid),
                  maxLines: 2,
                ),
              ),
              const SizedBox(width: WoTokens.space2),
              WoFilledButton.tonal(
                onPressed: _copyLink,
                child: const Text('复制链接'),
              ),
            ],
          ),
        ),
        const SizedBox(height: WoTokens.space2),
        Text(
          '永久有效，支持扫码浏览与点餐（不含步骤与作者），提交后将在 App 内收到通知，可随时关闭。',
          style: t.bodySmall?.copyWith(color: wo.fgDim),
          textAlign: TextAlign.center,
        ),
        const SizedBox(height: WoTokens.space4),
        WoFilledButton.icon(
          onPressed: (_savingImage || _busy) ? null : _savePosterToGallery,
          icon: _savingImage
              ? const SizedBox(
                  width: 16,
                  height: 16,
                  child: WoProgressIndicator(strokeWidth: 2),
                )
              : const Icon(Icons.download_outlined, size: 18),
          label: Text(_savingImage ? '正在保存…' : '保存二维码到相册'),
        ),
        const SizedBox(height: WoTokens.space2),
        WoOutlinedButton.icon(
          onPressed: (_busy || _savingImage) ? null : _confirmDisable,
          style: WoOutlinedButton.styleFrom(foregroundColor: wo.danger),
          icon: const Icon(Icons.link_off, size: 18),
          label: const Text('关闭分享'),
        ),
      ],
    );
  }

  Widget _buildDisabled(TextTheme t, WoColors wo) {
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: WoTokens.space5),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Center(
            child: Icon(Icons.link_off, size: 44, color: wo.fgDim),
          ),
          const SizedBox(height: WoTokens.space3),
          Text(
            '菜谱分享已关闭',
            style: t.titleMedium?.copyWith(fontWeight: FontWeight.w700),
            textAlign: TextAlign.center,
          ),
          const SizedBox(height: WoTokens.space2),
          Text(
            '开启后会生成永久有效的 H5 菜单二维码与链接，支持浏览全部菜谱并点餐，随时可再次关闭。',
            style: t.bodySmall?.copyWith(color: wo.fgMid),
            textAlign: TextAlign.center,
          ),
          const SizedBox(height: WoTokens.space5),
          WoFilledButton.icon(
            onPressed: _busy ? null : _enableShare,
            icon: const Icon(Icons.qr_code_2, size: 18),
            label: const Text('重新开启分享'),
          ),
        ],
      ),
    );
  }
}
