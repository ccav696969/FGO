let loadBlake3;
// 避免某些环境里 import 失败导致整个页面不可用
try {
  // blake3@2.1.7 的 browser-async.js 会先加载 wasm 并完成初始化
  // eslint-disable-next-line import/no-unresolved
  loadBlake3 = await import('https://cdn.jsdelivr.net/npm/blake3@2.1.7/browser-async.js').then(m => m.default);
} catch (e) {
  console.error('BLAKE3 loader import failed:', e);
}

window.blake3_load_error = null;
try {
  if (loadBlake3) {
    // 需要执行 loader 函数，拿到初始化后的 blake3 模块对象
    const loaded = await loadBlake3();
    if (loaded && typeof loaded.createHash === 'function') {
      window.blake3 = loaded;
    } else if (loaded && typeof loaded.hash === 'function') {
      // 兼容部分构建仅暴露 hash() 的情况，提供 createHash 兜底接口
      window.blake3 = {
        ...loaded,
        createHash() {
          const chunks = [];
          return {
            update(data) {
              chunks.push(data);
            },
            digest() {
              const totalLen = chunks.reduce((n, c) => n + (c ? c.length : 0), 0);
              const merged = new Uint8Array(totalLen);
              let offset = 0;
              chunks.forEach((c) => {
                if (!c) return;
                merged.set(c, offset);
                offset += c.length;
              });
              return loaded.hash(merged);
            },
          };
        },
      };
    } else {
      throw new Error('BLAKE3 模块不包含 createHash/hash 方法');
    }
  } else {
    throw new Error('BLAKE3 loader module not available');
  }
} catch (e) {
  window.blake3_load_error = e && e.message ? e.message : String(e);
  console.error('BLAKE3 加载失败：', e);
}

