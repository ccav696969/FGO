(() => {
  const fileInput = document.getElementById('fileInput');
  const folderInput = document.getElementById('folderInput');
  const pickFilesBtn = document.getElementById('pickFilesBtn');
  const pickFolderBtn = document.getElementById('pickFolderBtn');
  const dropZone = document.getElementById('dropZone');
  const categorySelect = document.getElementById('categorySelect');
  const tagSelect = document.getElementById('tagSelect');
  const targetFolderSelect = document.getElementById('targetFolderSelect');
  const albumInput = document.getElementById('albumInput');
  const subjectInput = document.getElementById('subjectInput');
  const uploadBtn = document.getElementById('uploadBtn');
  const statusText = document.getElementById('statusText');
  const errorText = document.getElementById('errorText');
  const progressBar = document.getElementById('progressBar');
  const statusList = document.getElementById('statusList');
  const fileCountText = document.getElementById('fileCountText');
  const folderSearchInput = document.getElementById('folderSearchInput');
  const folderTreeList = document.getElementById('folderTreeList');
  const folderRootBtn = document.getElementById('folderRootBtn');
  const selectedFolderLabel = document.getElementById('selectedFolderLabel');
  const categoryChipList = document.getElementById('categoryChipList');
  const tagChipList = document.getElementById('tagChipList');
  const selectedCategories = document.getElementById('selectedCategories');
  const selectedTags = document.getElementById('selectedTags');
  const tagSearchInput = document.getElementById('tagSearchInput');

  const CHUNK_SIZE = 8 * 1024 * 1024;
  const csrfToken = (document.cookie.match(/csrftoken=([^;]+)/) || [])[1] || '';

  let selectedItems = [];
  let folderRows = [];
  let folderRoots = [];
  let categoryRows = [];
  let tagRows = [];
  const expandedFolderIds = new Set();

  function setStatus(text) {
    statusText.textContent = text || '';
  }

  function setError(text) {
    errorText.textContent = text || '';
  }

  function setProgress(pct) {
    progressBar.style.width = `${Math.max(0, Math.min(100, pct))}%`;
  }

  function getSelectedIds(selectEl) {
    return Array.from(selectEl.selectedOptions || []).map((option) => Number(option.value)).filter(Number.isFinite);
  }

  function setSelectedIds(selectEl, ids) {
    const idSet = new Set((ids || []).map(Number));
    Array.from(selectEl.options || []).forEach((option) => {
      option.selected = idSet.has(Number(option.value));
    });
  }

  function addStatus(name, kind, detail) {
    const el = document.createElement('div');
    el.className = `status-item ${kind === 'ok' ? 'status-ok' : kind === 'exists' ? 'status-exists' : 'status-fail'}`;
    el.innerHTML = `<span>${name}</span><span>${detail}</span>`;
    statusList.prepend(el);
  }

  function flattenTree(nodes, depth = 0, rows = [], parentTrail = []) {
    (nodes || []).forEach((node) => {
      const trail = [...parentTrail, node.name];
      rows.push({ ...node, depth, trail });
      flattenTree(node.children || [], depth + 1, rows, trail);
    });
    return rows;
  }

  function renderSelectionGroup(container, items, onRemove) {
    if (!items.length) {
      container.innerHTML = '<span class="text-muted-soft small">未选择</span>';
      return;
    }
    container.innerHTML = items.map((item) => `
      <span class="selection-chip">
        <span>${item.name}</span>
        <button type="button" data-remove-id="${item.id}">×</button>
      </span>
    `).join('');
    container.querySelectorAll('[data-remove-id]').forEach((btn) => {
      btn.addEventListener('click', () => onRemove(Number(btn.dataset.removeId)));
    });
  }

  function renderFolderList(keyword = '') {
    const query = (keyword || '').trim().toLowerCase();
    const currentValue = targetFolderSelect.value || '';

    const rows = [];
    const walk = (nodes, depth) => {
      (nodes || []).forEach((row) => {
        const match = !query || row.name.toLowerCase().includes(query) || row.trail.join('/').toLowerCase().includes(query);
        const expanded = query ? true : expandedFolderIds.has(Number(row.id));
        if (match) {
          rows.push(`
            <div class="folder-node ${currentValue === String(row.id) ? 'active' : ''}" style="margin-left:${depth * 18}px;">
              <div class="folder-node-top">
                ${row.children && row.children.length
                  ? `<button type="button" class="folder-toggle-btn" data-toggle-folder="${row.id}">${expanded ? '−' : '+'}</button>`
                  : '<span class="folder-toggle-placeholder"></span>'
                }
                <div class="folder-node-main">
                  <span class="folder-node-icon">DIR</span>
                  <div class="folder-node-content">
                    <div class="folder-node-title">${row.name}</div>
                    <div class="folder-node-depth">第 ${row.depth + 1} 层目录</div>
                  </div>
                </div>
                <div class="folder-node-actions">
                  <button type="button" class="folder-node-btn" data-select-folder="${row.id}">${currentValue === String(row.id) ? '已选择' : '选择'}</button>
                </div>
              </div>
            </div>
          `);
        }
        if (row.children && row.children.length && expanded) {
          walk(row.children, depth + 1);
        }
      });
    };

    walk(folderRoots, 0);

    folderTreeList.innerHTML = rows.length ? rows.join('') : '<div class="surface-note folder-node-empty">没有找到匹配的目录。</div>';
    folderTreeList.querySelectorAll('[data-select-folder]').forEach((btn) => {
      btn.addEventListener('click', () => {
        targetFolderSelect.value = btn.dataset.selectFolder || '';
        updateFolderSelection();
        renderFolderList(folderSearchInput.value || '');
      });
    });
    folderTreeList.querySelectorAll('[data-toggle-folder]').forEach((btn) => {
      btn.addEventListener('click', () => {
        const id = Number(btn.dataset.toggleFolder);
        if (expandedFolderIds.has(id)) expandedFolderIds.delete(id);
        else expandedFolderIds.add(id);
        renderFolderList(folderSearchInput.value || '');
      });
    });
  }

  function updateFolderSelection() {
    const folderId = targetFolderSelect.value || '';
    const selected = folderRows.find((row) => String(row.id) === folderId);
    selectedFolderLabel.textContent = selected ? selected.trail.join(' / ') : '根目录';
  }

  function renderChipCloud(container, rows, selectedIds, onToggle, filterText = '') {
    const query = (filterText || '').trim().toLowerCase();
    const visibleRows = rows.filter((row) => !query || row.name.toLowerCase().includes(query) || (row.trail && row.trail.join('/').toLowerCase().includes(query)));

    container.innerHTML = visibleRows.map((row) => `
      <button
        type="button"
        class="taxonomy-chip ${selectedIds.includes(row.id) ? 'active' : ''}"
        data-chip-id="${row.id}"
        style="${container === categoryChipList && row.depth ? `margin-left:${Math.min(row.depth * 12, 24)}px;` : ''}"
      >
        <span>${row.name}</span>
      </button>
    `).join('');

    container.querySelectorAll('[data-chip-id]').forEach((btn) => {
      btn.addEventListener('click', () => onToggle(Number(btn.dataset.chipId)));
    });
  }

  function updateCategoriesUI() {
    const selectedIds = getSelectedIds(categorySelect);
    const selectedItems = categoryRows.filter((row) => selectedIds.includes(row.id));
    renderSelectionGroup(selectedCategories, selectedItems, (id) => {
      const next = selectedIds.filter((value) => value !== id);
      setSelectedIds(categorySelect, next);
      updateCategoriesUI();
    });
    renderChipCloud(categoryChipList, categoryRows, selectedIds, (id) => {
      const next = selectedIds.includes(id)
        ? selectedIds.filter((value) => value !== id)
        : [...selectedIds, id];
      setSelectedIds(categorySelect, next);
      updateCategoriesUI();
    });
  }

  function updateTagsUI() {
    const selectedIds = getSelectedIds(tagSelect);
    const selectedItems = tagRows.filter((row) => selectedIds.includes(row.id));
    renderSelectionGroup(selectedTags, selectedItems, (id) => {
      const next = selectedIds.filter((value) => value !== id);
      setSelectedIds(tagSelect, next);
      updateTagsUI();
    });
    renderChipCloud(tagChipList, tagRows, selectedIds, (id) => {
      const next = selectedIds.includes(id)
        ? selectedIds.filter((value) => value !== id)
        : [...selectedIds, id];
      setSelectedIds(tagSelect, next);
      updateTagsUI();
    }, tagSearchInput.value || '');
  }

  async function ensureBlake3Loaded(timeoutMs = 8000) {
    const start = Date.now();
    while (!window.blake3) {
      if (Date.now() - start > timeoutMs) throw new Error('BLAKE3 库加载失败');
      await new Promise((resolve) => setTimeout(resolve, 120));
    }
  }

  async function computeBlake3Hex(file) {
    await ensureBlake3Loaded();
    const hasher = window.blake3.createHash();
    let offset = 0;
    while (offset < file.size) {
      const slice = file.slice(offset, Math.min(offset + 1024 * 1024, file.size));
      const buf = await slice.arrayBuffer();
      hasher.update(new Uint8Array(buf));
      offset += 1024 * 1024;
    }
    return hasher.digest().toString('hex');
  }

  function bytesToBase64(bytes) {
    let binary = '';
    for (let i = 0; i < bytes.length; i++) binary += String.fromCharCode(bytes[i]);
    return btoa(binary);
  }

  async function encryptThumbnailArrayBuffer(plainBuf, blake3Hash) {
    const salt = crypto.getRandomValues(new Uint8Array(16));
    const iv = crypto.getRandomValues(new Uint8Array(12));
    const keyMaterial = await crypto.subtle.importKey('raw', new TextEncoder().encode(blake3Hash), { name: 'PBKDF2' }, false, ['deriveKey']);
    const key = await crypto.subtle.deriveKey(
      { name: 'PBKDF2', salt, iterations: 150000, hash: 'SHA-256' },
      keyMaterial,
      { name: 'AES-GCM', length: 256 },
      false,
      ['encrypt']
    );
    const ciphertext = await crypto.subtle.encrypt({ name: 'AES-GCM', iv }, key, plainBuf);
    return {
      algo: 'AES-GCM',
      iterations: 150000,
      salt_b64: bytesToBase64(salt),
      iv_b64: bytesToBase64(iv),
      ciphertext_b64: bytesToBase64(new Uint8Array(ciphertext)),
    };
  }

  function thumbSize(w, h, maxSide = 512) {
    if (!w || !h) return { w: null, h: null };
    if (w >= h) return { w: maxSide, h: Math.max(1, Math.round((h * maxSide) / w)) };
    return { h: maxSide, w: Math.max(1, Math.round((w * maxSide) / h)) };
  }

  async function videoMeta(file, blake3Hash) {
    const url = URL.createObjectURL(file);
    const video = document.createElement('video');
    video.preload = 'metadata';
    video.src = url;
    try {
      await new Promise((resolve, reject) => { video.onloadedmetadata = resolve; video.onerror = reject; });
      await new Promise((resolve, reject) => { video.onseeked = resolve; video.onerror = reject; video.currentTime = 0; });
      const size = thumbSize(video.videoWidth, video.videoHeight);
      const canvas = document.createElement('canvas');
      canvas.width = size.w;
      canvas.height = size.h;
      canvas.getContext('2d').drawImage(video, 0, 0, size.w, size.h);
      const blob = await new Promise((resolve) => canvas.toBlob(resolve, 'image/jpeg', 0.85));
      const enc = await encryptThumbnailArrayBuffer(await blob.arrayBuffer(), blake3Hash);
      return {
        width: video.videoWidth,
        height: video.videoHeight,
        duration: Number.isFinite(video.duration) ? video.duration : null,
        thumbnail: {
          ciphertext_b64: enc.ciphertext_b64,
          iv_b64: enc.iv_b64,
          salt_b64: enc.salt_b64,
          iterations: enc.iterations,
          algo: enc.algo,
          format: 'image/jpeg',
          thumb_width: size.w,
          thumb_height: size.h,
        },
      };
    } finally {
      URL.revokeObjectURL(url);
    }
  }

  async function imageMeta(file, blake3Hash) {
    const url = URL.createObjectURL(file);
    try {
      const img = new Image();
      img.decoding = 'async';
      img.src = url;
      await new Promise((resolve, reject) => { img.onload = resolve; img.onerror = reject; });
      const width = img.naturalWidth || img.width;
      const height = img.naturalHeight || img.height;
      const size = thumbSize(width, height);
      const canvas = document.createElement('canvas');
      canvas.width = size.w;
      canvas.height = size.h;
      canvas.getContext('2d').drawImage(img, 0, 0, size.w, size.h);
      const blob = await new Promise((resolve) => canvas.toBlob(resolve, 'image/jpeg', 0.85));
      const enc = await encryptThumbnailArrayBuffer(await blob.arrayBuffer(), blake3Hash);
      return {
        width,
        height,
        duration: null,
        thumbnail: {
          ciphertext_b64: enc.ciphertext_b64,
          iv_b64: enc.iv_b64,
          salt_b64: enc.salt_b64,
          iterations: enc.iterations,
          algo: enc.algo,
          format: 'image/jpeg',
          thumb_width: size.w,
          thumb_height: size.h,
        },
      };
    } finally {
      URL.revokeObjectURL(url);
    }
  }

  async function uploadChunk(file, blake3Hash, chunkIndex, totalChunks, uploadedAtIso) {
    const start = chunkIndex * CHUNK_SIZE;
    const end = Math.min(start + CHUNK_SIZE, file.size);
    const formData = new FormData();
    formData.append('chunk', file.slice(start, end), `chunk-${chunkIndex}`);
    formData.append('blake3_hash', blake3Hash);
    formData.append('chunk_index', String(chunkIndex));
    formData.append('total_chunks', String(totalChunks));
    formData.append('original_name', file.name);
    formData.append('uploaded_at', uploadedAtIso);
    const res = await fetch('/files/api/chunk/upload/', {
      method: 'POST',
      headers: { 'X-CSRFToken': csrfToken },
      body: formData,
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok || !data.ok) throw new Error(data.error || '上传分块失败');
    return data;
  }

  async function uploadOne(item, idx, total) {
    const file = item.file;
    setStatus(`(${idx + 1}/${total}) ${file.name}`);
    const blake3Hash = await computeBlake3Hex(file);
    const uploadedAtIso = new Date().toISOString();
    const totalChunks = Math.ceil(file.size / CHUNK_SIZE);
    const chunks = [];
    let mediaMeta = { width: null, height: null, duration: null, thumbnail: null };

    try {
      const mime = (file.type || '').toLowerCase();
      const name = (file.name || '').toLowerCase();
      if (mime.startsWith('video/') || /\.(mp4|mkv|webm|mov|avi)$/i.test(name)) {
        mediaMeta = await videoMeta(file, blake3Hash);
      } else if (mime.startsWith('image/') || /\.(jpg|jpeg|png|gif|webp|bmp)$/i.test(name)) {
        mediaMeta = await imageMeta(file, blake3Hash);
      }
    } catch (error) {
      console.warn('生成媒体元数据失败', error);
    }

    for (let i = 0; i < totalChunks; i++) {
      const resp = await uploadChunk(file, blake3Hash, i, totalChunks, uploadedAtIso);
      chunks.push({ index: i, uuid: resp.chunk_uuid, size: resp.size });
      setProgress(((idx + (i + 1) / totalChunks) / total) * 100);
    }

    const sourceFileData = {
      upload_id: crypto.randomUUID(),
      blake3_hash: blake3Hash,
      total_chunks: totalChunks,
      chunk_size: CHUNK_SIZE,
      total_size: file.size,
      original_name: file.name,
      chunks,
      width: mediaMeta.width,
      height: mediaMeta.height,
      duration: mediaMeta.duration,
      thumbnail: mediaMeta.thumbnail,
      category_ids: getSelectedIds(categorySelect),
      tag_ids: getSelectedIds(tagSelect),
      folder_id: targetFolderSelect.value ? Number(targetFolderSelect.value) : null,
      album: albumInput && albumInput.value ? albumInput.value.trim() : '',
      subject: subjectInput && subjectInput.value ? subjectInput.value.trim() : '',
      relative_dir_path: item.relativePath || '',
      uploaded_at: uploadedAtIso,
    };

    const res = await fetch('/files/api/upload/complete/', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrfToken },
      body: JSON.stringify({ source_file_data: sourceFileData }),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok || !data.ok) throw new Error(data.error || '完成提交失败');
    return data;
  }

  async function initTaxonomy() {
    const [foldersRes, categoriesRes, tagsRes] = await Promise.all([
      fetch('/files/api/folders/'),
      fetch('/files/api/categories/'),
      fetch('/files/api/tags/'),
    ]);
    const folders = await foldersRes.json();
    const categories = await categoriesRes.json();
    const tags = await tagsRes.json();

    folderRoots = (folders && folders.items) || [];
    folderRows = flattenTree(folderRoots);
    categoryRows = flattenTree((categories && categories.items) || []);
    tagRows = ((tags && tags.items) || []).map((tag) => ({ ...tag, depth: 0, trail: [tag.name] }));

    targetFolderSelect.innerHTML = '<option value="">根目录</option>' + folderRows.map((folder) =>
      `<option value="${folder.id}">${folder.trail.join(' / ')}</option>`
    ).join('');
    categorySelect.innerHTML = categoryRows.map((category) =>
      `<option value="${category.id}">${category.trail.join(' / ')}</option>`
    ).join('');
    tagSelect.innerHTML = tagRows.map((tag) => `<option value="${tag.id}">${tag.name}</option>`).join('');

    updateFolderSelection();
    renderFolderList('');
    updateCategoriesUI();
    updateTagsUI();
  }

  function collectSelection() {
    const files = Array.from(fileInput.files || []).map((file) => ({ file, relativePath: '' }));
    const folderFiles = Array.from(folderInput.files || []).map((file) => {
      const relativePath = file.webkitRelativePath || '';
      const dirPath = relativePath.includes('/') ? relativePath.split('/').slice(0, -1).join('/') : '';
      return { file, relativePath: dirPath };
    });
    selectedItems = [...files, ...folderFiles];
    fileCountText.textContent = selectedItems.length ? `已选择 ${selectedItems.length} 个文件` : '尚未选择文件';
  }

  function bindDropZone() {
    ['dragenter', 'dragover'].forEach((evt) => dropZone.addEventListener(evt, (event) => {
      event.preventDefault();
      dropZone.classList.add('is-dragover');
    }));
    ['dragleave', 'drop'].forEach((evt) => dropZone.addEventListener(evt, (event) => {
      event.preventDefault();
      dropZone.classList.remove('is-dragover');
    }));

    dropZone.addEventListener('drop', (event) => {
      const files = Array.from((event.dataTransfer && event.dataTransfer.files) || []);
      if (!files.length) return;
      selectedItems = files.map((file) => ({ file, relativePath: '' }));
      fileCountText.textContent = `已拖入 ${selectedItems.length} 个文件`;
    });
  }

  async function runUpload() {
    setError('');
    if (!selectedItems.length) {
      setError('请先选择文件或文件夹');
      return;
    }

    uploadBtn.disabled = true;
    statusList.innerHTML = '';
    try {
      for (let i = 0; i < selectedItems.length; i++) {
        try {
          const data = await uploadOne(selectedItems[i], i, selectedItems.length);
          addStatus(selectedItems[i].file.name, data.existed ? 'exists' : 'ok', data.existed ? '文件已存在' : '上传成功');
        } catch (error) {
          addStatus(selectedItems[i].file.name, 'fail', error.message || '上传失败');
        }
      }
      setStatus('上传完成');
      setProgress(100);
    } finally {
      uploadBtn.disabled = false;
    }
  }

  pickFilesBtn.addEventListener('click', () => fileInput.click());
  pickFolderBtn.addEventListener('click', () => folderInput.click());
  fileInput.addEventListener('change', collectSelection);
  folderInput.addEventListener('change', collectSelection);
  uploadBtn.addEventListener('click', runUpload);
  folderSearchInput.addEventListener('input', () => renderFolderList(folderSearchInput.value || ''));
  tagSearchInput.addEventListener('input', updateTagsUI);
  folderRootBtn.addEventListener('click', () => {
    expandedFolderIds.clear();
    renderFolderList(folderSearchInput.value || '');
  });

  bindDropZone();
  initTaxonomy().catch((err) => console.warn(err));
})();
