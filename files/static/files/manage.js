(() => {
  const searchInput = document.getElementById('searchInput');
  const sortBySelect = document.getElementById('sortBySelect');
  const sortDirSelect = document.getElementById('sortDirSelect');
  const refreshBtn = document.getElementById('refreshBtn');
  const fileListBody = document.getElementById('fileListBody');
  const paginationInfo = document.getElementById('paginationInfo');
  const prevPageBtn = document.getElementById('prevPageBtn');
  const nextPageBtn = document.getElementById('nextPageBtn');
  const selectAllCb = document.getElementById('selectAllCb');
  const batchDownloadBtn = document.getElementById('batchDownloadBtn');
  const listModeBtn = document.getElementById('listModeBtn');
  const treeModeBtn = document.getElementById('treeModeBtn');
  const listView = document.getElementById('listView');
  const treeView = document.getElementById('treeView');
  const listPager = document.getElementById('listPager');
  const treeRoot = document.getElementById('treeRoot');
  const csrfToken = (document.cookie.match(/csrftoken=([^;]+)/) || [])[1] || '';
  const previewModal = new bootstrap.Modal(document.getElementById('previewModal'));
  const previewModalTitle = document.getElementById('previewModalTitle');
  const previewModalBody = document.getElementById('previewModalBody');
  const previewModalError = document.getElementById('previewModalError');

  const pageSize = 20;
  let currentPage = 1;
  let lastTotalPages = 1;
  let currentMode = 'list';
  let treeData = { roots: [], ungrouped_files: [] };
  let navPath = [];

  function formatBytes(bytes) {
    if (!bytes) return '0 B';
    const k = 1024;
    const sizes = ['B', 'KB', 'MB', 'GB', 'TB'];
    const i = Math.floor(Math.log(bytes) / Math.log(k));
    return `${(bytes / Math.pow(k, i)).toFixed(2)} ${sizes[i]}`;
  }

  function chips(items) {
    return (items || []).map((x) =>
      `<span class="badge-chip" style="background:${x.color || '#59a8ff'}22;border:1px solid ${x.color || '#59a8ff'}55;">${x.name}</span>`
    ).join('');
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
      ['decrypt']
    );
    const plainBuf = await crypto.subtle.decrypt({ name: 'AES-GCM', iv: base64ToBytes(iv_b64) }, aesKey, base64ToBytes(ciphertext_b64));
    return new Uint8Array(plainBuf);
  }

  function renderRows(items) {
    if (!items.length) {
      fileListBody.innerHTML = '<div class="surface-note text-center py-4">暂无数据</div>';
      return;
    }

    fileListBody.innerHTML = items.map((item) => `
      <div class="file-row">
        <div>
          <input class="row-cb" type="checkbox" value="${item.id}">
        </div>
        <div>
          ${item.thumbnail_addr ? `<img id="thumb-${item.id}" class="thumb-img" alt="thumb" loading="lazy">` : '<div class="thumb-loading"></div>'}
        </div>
        <div class="file-main-col">
          <div class="file-title">${item.name}</div>
          <div class="file-hash">${item.blake3_hash}</div>
        </div>
        <div class="file-meta-col">
          <div class="file-meta-title">文件信息</div>
          <div class="file-meta-value">${formatBytes(item.size)}</div>
          <div class="file-meta-sub">${item.width && item.height ? `${item.width} × ${item.height}` : '无尺寸信息'}${item.duration != null ? ` · ${Number(item.duration).toFixed(2)}s` : ''}</div>
        </div>
        <div class="file-tags-col">
          <div class="file-meta-title">标签信息</div>
          <div class="badge-cloud mt-2">${chips(item.categories)}${chips(item.tags)}${chips(item.folders)}</div>
          ${item.file_type === 'video' && item.hls_ready ? '<div class="small text-success mt-2">HLS 已就绪</div>' : ''}
          <div class="file-meta-sub mt-2">${item.uploaded_at || '-'}</div>
        </div>
        <div class="file-actions">
          <button class="btn btn-sm btn-outline-secondary preview-btn" data-id="${item.id}" data-name="${item.name.replace(/"/g, '&quot;')}">预览</button>
          <a class="btn btn-sm btn-outline-primary" href="/files/api/download/?id=${item.id}">下载</a>
          ${item.file_type === 'video' && !item.hls_ready ? `<button class="btn btn-sm btn-primary hls-btn" data-id="${item.id}">生成 HLS</button>` : ''}
        </div>
      </div>
    `).join('');

    bindHlsButtons();
    bindPreviewButtons();
    loadThumbs(items);
  }

  async function openPreview(fileId, fileName) {
    previewModalTitle.textContent = `预览：${fileName || `#${fileId}`}`;
    previewModalError.textContent = '';
    previewModalError.hidden = true;
    previewModalBody.innerHTML = '<div class="text-muted py-5">正在加载预览...</div>';
    previewModal.show();

    try {
      const res = await fetch(`/files/api/preview/meta/?id=${encodeURIComponent(fileId)}`);
      const data = await res.json().catch(() => ({}));
      if (!res.ok || !data.ok) throw new Error(data.error || '加载预览失败');

      const body = document.createElement('div');
      body.className = 'preview-content';

      if (data.file_type === 'video') {
        const video = document.createElement('video');
        video.className = 'preview-media preview-video';
        video.controls = true;
        video.autoplay = true;
        video.src = (data.hls_ready && data.hls_url) ? data.hls_url : data.stream_url;
        body.appendChild(video);
      } else if (data.file_type === 'image') {
        const img = document.createElement('img');
        img.className = 'preview-media preview-image';
        img.src = data.stream_url;
        body.appendChild(img);
      } else if (data.file_type === 'audio') {
        const audio = document.createElement('audio');
        audio.className = 'preview-audio';
        audio.controls = true;
        audio.src = data.stream_url;
        body.appendChild(audio);
      } else {
        const iframe = document.createElement('iframe');
        iframe.className = 'preview-iframe';
        iframe.src = data.stream_url;
        body.appendChild(iframe);
      }

      previewModalBody.innerHTML = '';
      previewModalBody.appendChild(body);
    } catch (error) {
      previewModalBody.innerHTML = '';
      previewModalError.textContent = error.message || String(error);
      previewModalError.hidden = false;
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

  async function loadList(page = 1) {
    const params = new URLSearchParams();
    params.set('page', String(page));
    params.set('page_size', String(pageSize));
    params.set('q', (searchInput.value || '').trim());
    params.set('sort_by', sortBySelect.value || 'created_time');
    params.set('sort_dir', sortDirSelect.value || 'desc');

    const res = await fetch(`/files/api/list/?${params.toString()}`);
    const data = await res.json().catch(() => ({}));
    if (!res.ok || !data.ok) throw new Error(data.error || '加载失败');

    currentPage = data.page || 1;
    lastTotalPages = data.total_pages || 1;
    paginationInfo.textContent = `第 ${currentPage} 页 / 共 ${lastTotalPages} 页，合计 ${data.total} 项`;
    renderRows(data.items || []);
  }

  async function loadTreeData() {
    const res = await fetch('/files/api/tree/');
    const data = await res.json().catch(() => ({}));
    if (!res.ok || !data.ok) throw new Error(data.error || '加载目录树失败');
    treeData = data;
  }

  function getCurrentNode() {
    let nodes = treeData.roots || [];
    let node = null;
    for (const id of navPath) {
      node = nodes.find((item) => item.id === id) || null;
      if (!node) break;
      nodes = node.children || [];
    }
    return node;
  }

  function getBreadcrumbs() {
    const breadcrumbs = [{ id: null, name: '根目录' }];
    let nodes = treeData.roots || [];
    for (const id of navPath) {
      const node = nodes.find((item) => item.id === id);
      if (!node) break;
      breadcrumbs.push({ id: node.id, name: node.name });
      nodes = node.children || [];
    }
    return breadcrumbs;
  }

  function renderTreeExplorer() {
    const current = getCurrentNode();
    const folders = current ? (current.children || []) : (treeData.roots || []);
    const files = current ? (current.files || []) : (treeData.ungrouped_files || []);
    const breadcrumbs = getBreadcrumbs();

    treeRoot.innerHTML = `
      <div class="explorer-shell">
        <div class="explorer-toolbar">
          <div class="explorer-breadcrumbs">
            ${breadcrumbs.map((crumb, index) => `
              <button
                type="button"
                class="crumb-btn ${index === breadcrumbs.length - 1 ? 'active' : ''}"
                data-crumb-index="${index}"
              >
                ${crumb.name}
              </button>
            `).join('')}
          </div>
          <div class="explorer-actions">
            <button class="btn btn-outline-secondary btn-sm" id="treeBackBtn" ${navPath.length ? '' : 'disabled'}>返回上级</button>
            <button class="btn btn-outline-primary btn-sm" id="treeRootBtn">回到根目录</button>
          </div>
        </div>

        <div class="explorer-grid">
          ${folders.map((folder) => `
            <div class="explorer-item folder" data-open-folder="${folder.id}">
              <div class="explorer-icon folder-icon">DIR</div>
              <div class="explorer-title">${folder.name}</div>
              <div class="explorer-subtitle">点击进入此目录</div>
              <div class="explorer-file-meta">包含 ${(folder.children || []).length} 个子目录 · ${(folder.files || []).length} 个文件</div>
            </div>
          `).join('')}

          ${files.map((file) => `
            <div class="explorer-item file">
              <div class="explorer-icon file-icon">${(file.file_type || 'file').slice(0, 3).toUpperCase()}</div>
              <div class="explorer-title">${file.name}</div>
              <div class="explorer-subtitle">${formatBytes(file.size || 0)}</div>
              <div class="explorer-file-meta">直接下载或返回列表查看详情</div>
              <div class="explorer-file-actions">
                <a class="btn btn-sm btn-outline-primary" href="/files/api/download/?id=${file.id}">下载</a>
              </div>
            </div>
          `).join('')}
        </div>
      </div>
    `;

    treeRoot.querySelectorAll('[data-open-folder]').forEach((el) => {
      el.addEventListener('click', () => {
        navPath.push(Number(el.dataset.openFolder));
        renderTreeExplorer();
      });
    });

    treeRoot.querySelectorAll('[data-crumb-index]').forEach((el) => {
      el.addEventListener('click', () => {
        const index = Number(el.dataset.crumbIndex);
        navPath = navPath.slice(0, Math.max(0, index - 1));
        renderTreeExplorer();
      });
    });

    document.getElementById('treeBackBtn').addEventListener('click', () => {
      if (!navPath.length) return;
      navPath.pop();
      renderTreeExplorer();
    });

    document.getElementById('treeRootBtn').addEventListener('click', () => {
      navPath = [];
      renderTreeExplorer();
    });
  }

  async function loadTree() {
    await loadTreeData();
    renderTreeExplorer();
  }

  function bindHlsButtons() {
    document.querySelectorAll('.hls-btn').forEach((btn) => {
      btn.addEventListener('click', async () => {
        btn.disabled = true;
        btn.textContent = '生成中...';
        const res = await fetch('/files/api/hls/generate/', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrfToken },
          body: JSON.stringify({ id: Number(btn.dataset.id) }),
        });
        const data = await res.json().catch(() => ({}));
        if (!res.ok || !data.ok) alert(data.error || 'HLS 生成失败');
        loadList(currentPage).catch(() => {});
      });
    });
  }

  function switchMode(mode) {
    currentMode = mode;
    const isList = mode === 'list';
    listView.classList.toggle('d-none', !isList);
    listPager.classList.toggle('d-none', !isList);
    treeView.classList.toggle('d-none', isList);
    listModeBtn.classList.toggle('btn-primary', isList);
    listModeBtn.classList.toggle('btn-outline-primary', !isList);
    treeModeBtn.classList.toggle('btn-primary', !isList);
    treeModeBtn.classList.toggle('btn-outline-primary', isList);
    if (isList) loadList(currentPage).catch(() => {});
    else loadTree().catch(() => {});
  }

  selectAllCb.addEventListener('change', () => {
    document.querySelectorAll('.row-cb').forEach((cb) => { cb.checked = selectAllCb.checked; });
  });

  batchDownloadBtn.addEventListener('click', () => {
    const ids = Array.from(document.querySelectorAll('.row-cb:checked')).map((cb) => cb.value);
    ids.forEach((id) => window.open(`/files/api/download/?id=${id}`, '_blank'));
  });

  listModeBtn.addEventListener('click', () => switchMode('list'));
  treeModeBtn.addEventListener('click', () => switchMode('tree'));
  refreshBtn.addEventListener('click', () => (currentMode === 'list' ? loadList(currentPage) : loadTree()).catch(() => {}));
  prevPageBtn.addEventListener('click', () => { if (currentPage > 1) loadList(currentPage - 1).catch(() => {}); });
  nextPageBtn.addEventListener('click', () => { if (currentPage < lastTotalPages) loadList(currentPage + 1).catch(() => {}); });

  let timer = null;
  [searchInput, sortBySelect, sortDirSelect].forEach((el) => {
    el.addEventListener('input', () => {
      clearTimeout(timer);
      timer = setTimeout(() => loadList(1).catch(() => {}), 250);
    });
    el.addEventListener('change', () => {
      clearTimeout(timer);
      timer = setTimeout(() => loadList(1).catch(() => {}), 50);
    });
  });

  loadList(1).catch(() => {});
})();
