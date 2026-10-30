// src 使用页面通过家庭鉴权下载的临时文件；没有上传头像或加载失败时显示 emoji。
Component({
  properties: { src: String, emoji: { type: String, value: '👤' }, size: { type: Number, value: 44 }, label: String },
  data: { failed: false },
  observers: { src() { this.setData({ failed: false }); } },
  methods: { onError() { this.setData({ failed: true }); } },
});
