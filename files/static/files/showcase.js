(() => {
  const searchInput = document.getElementById('searchInput');
  const sortBySelect = document.getElementById('sortBySelect');
  const viewModeSelect = document.getElementById('viewModeSelect');
  const refreshBtn = document.getElementById('refreshBtn');
  const goPageBtn = document.getElementById('goPageBtn');
  const prevBtn = document.getElementById('prevBtn');
  const nextBtn = document.getElementById('nextBtn');
  const pageInput = document.getElementById('pageInput');
  const pageInfo = document.getElementById('pageInfo');
  const container = document.getElementById('showcaseContainer');
  const folderSidebar = document.getElementById('folderSidebar');
  const sidebarToggleBtn = document.getElementById('sidebarToggleBtn');
  const folderBackBtn = document.getElementById('folderBackBtn');
  const folderRootBtn = document.getElementById('folderRootBtn');
  const folderPathInfo = document.getElementById('folderPathInfo');
  const folderListContainer = document.getElementById('folderListContainer');
  function normalizeCsrfToken(raw) {
    const token = (raw || '').trim();
    return /^[A-Za-z0-9]{32}$/.test(token) || /^[A-Za-z0-9]{64}$/.test(token) ? token : '';
  }

  function getCsrfToken() {
    const metaToken = document.querySelector('meta[name="csrf-token"]')?.getAttribute('content') || '';
    const normalizedMetaToken = normalizeCsrfToken(metaToken);
    if (normalizedMetaToken) return normalizedMetaToken;

    const matched = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/);
    if (!matched || !matched[1]) return '';
    try {
      return normalizeCsrfToken(decodeURIComponent(matched[1]));
    } catch (_) {
      return normalizeCsrfToken(matched[1]);
    }
  }

  const csrfToken = getCsrfToken();
  const previewModal = new bootstrap.Modal(document.getElementById('showcasePreviewModal'));
  const previewTitle = document.getElementById('showcasePreviewTitle');
  const previewBody = document.getElementById('showcasePreviewBody');
  const previewError = document.getElementById('showcasePreviewError');

  let currentPage = 1;
  let totalPages = 1;
  let folderTree = [];
  let folderStack = [];

  function formatBytes(bytes) {
    if (!bytes) return '0 B';
    const k = 1024;
    const sizes = ['B', 'KB', 'MB', 'GB', 'TB'];
    const i = Math.floor(Math.log(bytes) / Math.log(k));
    return `${(bytes / Math.pow(k, i)).toFixed(2)} ${sizes[i]}`;
  }

  function base64ToBytes(b64) {
    const bin = atob(b64);
    const bytes = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
    return bytes;
  }

  async function decryptThumbnailBytes({ ciphertext_b64, salt_b64, iv_b64, iterations }, keyMaterial) {
    const keyMaterialKey = await crypto.subtle.importKey('raw', new TextEncoder().encode(keyMaterial), { name: 'PBKDF2' }, false, ['deriveKey']);
    const aesKey = await crypto.subtle.deriveKey(
      { name: 'PBKDF2', salt: base64ToBytes(salt_b64), iterations: Number(iterations), hash: 'SHA-256' },
      keyMaterialKey,
      { name: 'AES-GCM', length: 256 },
      false,
      ['decrypt'],
    );
    const plainBuf = await crypto.subtle.decrypt({ name: 'AES-GCM', iv: base64ToBytes(iv_b64) }, aesKey, base64ToBytes(ciphertext_b64));
    return new Uint8Array(plainBuf);
  }

  function chips(list) {
    return (list || []).map((x) => {
      const color = x.color || '#59a8ff';
      return `<span class="badge-chip" style="background:${color}22;border-color:${color}66;color:${color};">${x.name}</span>`;
    }).join('');
  }

  function renderStars(item) {
    const avg = item.rating_avg || 0;
    const stars = [1, 2, 3, 4, 5].map((value) =>
      `<button class="star-btn rate-btn" data-id="${item.id}" data-score="${value}">${value <= Math.round(avg) ? '★' : '☆'}</button>`
    ).join('');
    return `<div class="d-flex align-items-center justify-content-between"><div>${stars}</div><small class="rating-text" data-role="rating-text">${avg ? avg.toFixed(1) : '-'} (${item.rating_count || 0})</small></div>`;
  }

  function previewThumb(item) {
    if (item.file_type === 'image') {
      return item.thumbnail_addr
        ? `<img id="thumb-${item.id}" alt="thumb" loading="lazy">`
        : '<div class="thumb-loading"></div>';
    }
    if (item.file_type === 'video') {
      return item.thumbnail_addr
        ? `<img id="thumb-${item.id}" alt="thumb" loading="lazy">`
        : '<span>VIDEO</span>';
    }
    if (item.file_type === 'audio') return '<span>AUDIO</span>';
    return '<span>FILE</span>';
  }

  function render(items) {
    container.className = viewModeSelect.value === 'waterfall' ? 'view-waterfall' : 'view-grid';
    if (!items.length) {
      container.innerHTML = '<div class="surface-note text-center py-5">没有找到符合条件的内容。</div>';
      return;
    }

    container.innerHTML = items.map((item) => `
      <div class="show-card" data-file-id="${item.id}">
        <div class="thumb-box">${previewThumb(item)}</div>
        <div class="show-body">
          <div class="fw-semibold text-truncate">${item.name}</div>
          <div class="small meta-line">${formatBytes(item.size)} · ${item.uploaded_at || '-'}</div>
          <div class="mt-2">${chips(item.categories)}${chips(item.tags)}${chips(item.folders)}</div>
          <div class="mt-3">${renderStars(item)}</div>
          <div class="d-flex gap-2 mt-3">
            <button class="btn btn-sm btn-outline-secondary preview-btn" data-id="${item.id}" data-name="${item.name.replace(/"/g, '&quot;')}">预览</button>
            <a class="btn btn-sm btn-outline-primary" href="/files/api/download/?id=${item.id}">下载</a>
          </div>
        </div>
      </div>
    `).join('');

    bindRateButtons();
    bindPreviewButtons();
    loadThumbs(items);
  }

  async function openPreview(fileId, fileName) {
    previewTitle.textContent = `预览：${fileName || `#${fileId}`}`;
    previewError.textContent = '';
    previewError.hidden = true;
    previewBody.innerHTML = '<div class="text-muted py-5">正在加载预览...</div>';
    previewModal.show();

    try {
      const res = await fetch(`/files/api/preview/meta/?id=${encodeURIComponent(fileId)}`);
      const data = await res.json().catch(() => ({}));
      if (!res.ok || !data.ok) throw new Error(data.error || '加载预览失败');

      const box = document.createElement('div');
      box.className = 'preview-content';

      if (data.file_type === 'video') {
        const video = document.createElement('video');
        video.className = 'preview-media preview-video';
        video.controls = true;
        video.autoplay = true;
        video.src = (data.hls_ready && data.hls_url) ? data.hls_url : data.stream_url;
        box.appendChild(video);
      } else if (data.file_type === 'image') {
        const img = document.createElement('img');
        img.className = 'preview-media preview-image';
        img.src = data.stream_url;
        box.appendChild(img);
      } else if (data.file_type === 'audio') {
        const audio = document.createElement('audio');
        audio.className = 'preview-audio';
        audio.controls = true;
        audio.src = data.stream_url;
        box.appendChild(audio);
      } else {
        const iframe = document.createElement('iframe');
        iframe.className = 'preview-iframe';
        iframe.src = data.stream_url;
        box.appendChild(iframe);
      }

      previewBody.innerHTML = '';
      previewBody.appendChild(box);
    } catch (error) {
      previewBody.innerHTML = '';
      previewError.textContent = error.message || String(error);
      previewError.hidden = false;
    }
  }

  function bindPreviewButtons() {
    document.querySelectorAll('.preview-btn').forEach((btn) => {
      btn.addEventListener('click', () => openPreview(Number(btn.dataset.id), btn.dataset.name || ''));
    });
  }

  async function loadThumbs(items) {
    const list = (items || []).filter((item) => item && item.id && item.thumbnail_addr);
    for (const item of list) {
      const img = document.getElementById(`thumb-${item.id}`);
      if (!img) continue;
      try {
        const res = await fetch(`/files/api/thumbnail/get/?id=${item.id}`);
        const data = await res.json().catch(() => ({}));
        if (!res.ok || !data.ok) continue;

        const tc = data.thumbnail_crypto || {};
        if (!data.ciphertext_b64 || !tc.salt_b64 || !tc.iv_b64 || !tc.iterations) continue;

        const plain = await decryptThumbnailBytes(
          { ciphertext_b64: data.ciphertext_b64, salt_b64: tc.salt_b64, iv_b64: tc.iv_b64, iterations: tc.iterations },
          item.blake3_hash
        );
        const blob = new Blob([plain], { type: data.format || 'image/jpeg' });
        img.src = URL.createObjectURL(blob);
      } catch (_) {
        // ignore thumbnail failures
      }
    }
  }

  async function load(page = 1) {
    const params = new URLSearchParams();
    params.set('page', String(page));
    params.set('page_size', '24');
    params.set('q', (searchInput.value || '').trim());
    params.set('sort_by', sortBySelect.value || 'created_time');
    params.set('sort_dir', 'desc');
    const currentFolderPath = folderStack.length ? (folderStack[folderStack.length - 1].path || '') : '';
    if (currentFolderPath) params.set('folder_path', currentFolderPath);

    const res = await fetch(`/files/api/list/?${params.toString()}`);
    const data = await res.json().catch(() => ({}));
    if (!res.ok || !data.ok) throw new Error(data.error || '加载失败');

    currentPage = data.page || 1;
    totalPages = data.total_pages || 1;
    pageInfo.textContent = `第 ${currentPage} / ${totalPages} 页，共 ${data.total} 项`;
    render(data.items || []);
  }

  function renderFolderList() {
    if (!folderListContainer || !folderPathInfo) return;
    const children = folderStack.length ? (folderStack[folderStack.length - 1].children || []) : folderTree;
    const currentPath = folderStack.length ? (folderStack[folderStack.length - 1].path || '') : '';
    folderPathInfo.textContent = `当前位置：${currentPath || '根目录'}`;
    if (folderBackBtn) folderBackBtn.disabled = folderStack.length === 0;

    if (!children.length) {
      folderListContainer.innerHTML = '<div class="folder-empty">当前目录下没有子文件夹。</div>';
      return;
    }

    folderListContainer.innerHTML = children.map((node) => `
      <button class="folder-item" type="button" data-folder-id="${node.id}">
        <span class="folder-item-name">${node.name}</span>
        <span class="folder-item-meta">${(node.children || []).length ? `${node.children.length} 项` : '进入'}</span>
      </button>
    `).join('');

    folderListContainer.querySelectorAll('.folder-item').forEach((btn) => {
      btn.addEventListener('click', () => {
        const folderId = Number(btn.dataset.folderId || 0);
        const target = children.find((item) => item.id === folderId);
        if (!target) return;
        folderStack.push(target);
        renderFolderList();
        load(1).catch((err) => alert(err.message || err));
      });
    });
  }

  async function loadFolders() {
    if (!folderListContainer) return;
    folderListContainer.innerHTML = '<div class="folder-empty">正在加载目录...</div>';
    const res = await fetch('/files/api/folders/');
    const data = await res.json().catch(() => ({}));
    if (!res.ok || !data.ok) throw new Error(data.error || '加载目录失败');
    folderTree = Array.isArray(data.items) ? data.items : [];
    folderStack = [];
    renderFolderList();
  }

  function bindFolderActions() {
    if (sidebarToggleBtn && folderSidebar) {
      sidebarToggleBtn.addEventListener('click', () => {
        folderSidebar.classList.toggle('is-collapsed');
        sidebarToggleBtn.textContent = folderSidebar.classList.contains('is-collapsed') ? '展开' : '收起';
      });
    }

    if (folderBackBtn) {
      folderBackBtn.addEventListener('click', () => {
        if (!folderStack.length) return;
        folderStack.pop();
        renderFolderList();
        load(1).catch((err) => alert(err.message || err));
      });
    }

    if (folderRootBtn) {
      folderRootBtn.addEventListener('click', () => {
        folderStack = [];
        renderFolderList();
        load(1).catch((err) => alert(err.message || err));
      });
    }
  }

  function updateCardRating(fileId, avg, count) {
    const card = document.querySelector(`.show-card[data-file-id="${fileId}"]`);
    if (!card) return;

    const rounded = Math.round(Number(avg || 0));
    card.querySelectorAll('.rate-btn').forEach((starBtn) => {
      const value = Number(starBtn.dataset.score || 0);
      starBtn.textContent = value <= rounded ? '★' : '☆';
    });

    const ratingText = card.querySelector('[data-role="rating-text"]');
    if (ratingText) {
      const displayAvg = avg ? Number(avg).toFixed(1) : '-';
      ratingText.textContent = `${displayAvg} (${Number(count || 0)})`;
    }
  }

  function bindRateButtons() {
    document.querySelectorAll('.rate-btn').forEach((btn) => {
      btn.addEventListener('click', async () => {
        const fileId = Number(btn.dataset.id);
        const score = Number(btn.dataset.score);
        if (!csrfToken) {
          alert('评分失败：CSRF Token 无效，请刷新页面后重试');
          return;
        }
        const res = await fetch('/files/api/rate/', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrfToken },
          body: JSON.stringify({ file_id: fileId, score }),
        });
        const data = await res.json().catch(() => ({}));
        if (!res.ok || !data.ok) {
          alert(data.error || '评分失败');
          return;
        }
        updateCardRating(fileId, data.rating_avg, data.rating_count);
      });
    });
  }

  refreshBtn.addEventListener('click', () => load(1).catch((err) => alert(err.message || err)));
  goPageBtn.addEventListener('click', () => {
    const page = Number(pageInput.value || 1);
    if (!Number.isFinite(page) || page < 1) return;
    load(page).catch((err) => alert(err.message || err));
  });
  prevBtn.addEventListener('click', () => { if (currentPage > 1) load(currentPage - 1).catch(() => {}); });
  nextBtn.addEventListener('click', () => { if (currentPage < totalPages) load(currentPage + 1).catch(() => {}); });
  viewModeSelect.addEventListener('change', () => load(currentPage).catch(() => {}));

  let timer = null;
  searchInput.addEventListener('input', () => {
    clearTimeout(timer);
    timer = setTimeout(() => load(1).catch(() => {}), 300);
  });
  sortBySelect.addEventListener('change', () => load(1).catch(() => {}));

  bindFolderActions();
  loadFolders()
    .then(() => load(1))
    .catch((err) => {
      container.innerHTML = `<div class="surface-note text-danger">${err.message || err}</div>`;
      if (folderListContainer) {
        folderListContainer.innerHTML = `<div class="folder-empty text-danger">${err.message || err}</div>`;
      }
    });
})();
