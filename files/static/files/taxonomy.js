(() => {
  const navBtns = document.querySelectorAll('.nav-link');
  const body = document.getElementById('tableBody');
  const searchInput = document.getElementById('searchInput');
  const openCreateModalBtn = document.getElementById('openCreateModalBtn');
  const modalEl = document.getElementById('taxonomyEditModal');
  const modalTitle = document.getElementById('taxonomyModalTitle');
  const modalItemId = document.getElementById('modalItemId');
  const modalNameInput = document.getElementById('modalNameInput');
  const modalColorInput = document.getElementById('modalColorInput');
  const modalSortInput = document.getElementById('modalSortInput');
  const modalParentWrap = document.getElementById('modalParentWrap');
  const modalParentInput = document.getElementById('modalParentInput');
  const folderParentTree = document.getElementById('folderParentTree');
  const modalErrorText = document.getElementById('modalErrorText');
  const confirmSaveBtn = document.getElementById('confirmSaveBtn');
  const confirmDeleteBtn = document.getElementById('confirmDeleteBtn');
  const csrfToken = (document.cookie.match(/csrftoken=([^;]+)/) || [])[1] || '';
  const modal = new bootstrap.Modal(modalEl);

  let kind = 'categories';
  let items = [];
  let treeItems = [];
  let modalMode = 'create';
  let selectedFolderParentId = null;

  function flattenTree(nodes, rows = []) {
    (nodes || []).forEach((node) => {
      rows.push(node);
      flattenTree(node.children || [], rows);
    });
    return rows;
  }

  function kindLabel(value) {
    if (value === 'categories') return '分类';
    if (value === 'tags') return '标签';
    return '目录';
  }

  async function fetchItems() {
    const q = encodeURIComponent((searchInput.value || '').trim());
    const res = await fetch(`/files/api/${kind}/?q=${q}`);
    const data = await res.json().catch(() => ({}));
    if (!res.ok || !data.ok) throw new Error(data.error || '加载失败');
    treeItems = kind === 'tags' ? [] : (data.items || []);
    items = kind === 'tags' ? (data.items || []) : flattenTree(treeItems);
    render();
  }

  function render() {
    if (!items.length) {
      body.innerHTML = '<div class="surface-note text-center">暂无数据</div>';
      return;
    }

    body.innerHTML = items.map((item) => `
      <div class="taxonomy-item">
        <div class="taxonomy-item-main">
          <div class="d-flex align-items-center gap-3 flex-shrink-0">
            <div class="taxonomy-item-name">${item.name}</div>
            <div class="taxonomy-item-kind">${kindLabel(kind)}</div>
          </div>
          <div class="taxonomy-item-meta-row">
            <div class="taxonomy-inline-meta">
              <span class="taxonomy-item-label">颜色</span>
              <span class="color-badge">
                <span class="color-dot" style="background:${item.color || '#59a8ff'}"></span>
                <span>${item.color || '-'}</span>
              </span>
            </div>
            <div class="taxonomy-item-path taxonomy-inline-meta"><span class="taxonomy-item-label">路径</span><span>${item.path || '-'}</span></div>
            <div class="taxonomy-item-sort taxonomy-inline-meta"><span class="taxonomy-item-label">排序</span><span>${item.sort_order || 0}</span></div>
          </div>
        </div>
        <div class="taxonomy-item-actions">
          <button class="btn btn-sm btn-outline-secondary edit-btn" data-id="${item.id}">编辑</button>
          <button class="btn btn-sm btn-outline-danger del-btn" data-id="${item.id}">删除</button>
        </div>
      </div>
    `).join('');

    bindOps();
  }

  function renderFolderParentTree(editingId, currentParentId) {
    if (kind !== 'folders') return;
    const rows = [
      `<div class="tree-pick-item ${currentParentId == null ? 'active' : ''}" data-parent-id="">根目录</div>`
    ];

    const walk = (nodes, depth) => {
      (nodes || []).forEach((node) => {
        if (editingId != null && Number(node.id) === Number(editingId)) return;
        rows.push(
          `<div class="tree-pick-item ${Number(currentParentId) === Number(node.id) ? 'active' : ''}" data-parent-id="${node.id}" style="margin-left:${depth * 14}px;">${node.name}</div>`
        );
        walk(node.children || [], depth + 1);
      });
    };

    walk(treeItems || [], 0);
    folderParentTree.innerHTML = rows.join('');
    folderParentTree.querySelectorAll('.tree-pick-item').forEach((el) => {
      el.addEventListener('click', () => {
        folderParentTree.querySelectorAll('.tree-pick-item').forEach((x) => x.classList.remove('active'));
        el.classList.add('active');
        const parentId = el.dataset.parentId;
        selectedFolderParentId = parentId === '' ? null : Number(parentId);
        modalParentInput.value = parentId === '' ? '' : String(parentId);
      });
    });
  }

  function openCreateModal() {
    modalMode = 'create';
    modalTitle.textContent = `新建${kindLabel(kind)}`;
    modalItemId.value = '';
    modalNameInput.value = '';
    modalColorInput.value = kind === 'folders' ? '#36d399' : '#59a8ff';
    modalSortInput.value = '0';
    modalParentInput.value = '';
    selectedFolderParentId = null;
    modalErrorText.textContent = '';
    modalParentWrap.classList.toggle('d-none', kind === 'tags');
    folderParentTree.classList.toggle('d-none', kind !== 'folders');
    renderFolderParentTree(null, null);
    confirmDeleteBtn.classList.add('d-none');
    modal.show();
  }

  function openEditModal(item) {
    modalMode = 'edit';
    modalTitle.textContent = `编辑${kindLabel(kind)}`;
    modalItemId.value = String(item.id);
    modalNameInput.value = item.name || '';
    modalColorInput.value = item.color || (kind === 'folders' ? '#36d399' : '#59a8ff');
    modalSortInput.value = String(item.sort_order || 0);
    modalParentInput.value = item.parent_id == null ? '' : String(item.parent_id);
    selectedFolderParentId = item.parent_id == null ? null : Number(item.parent_id);
    modalErrorText.textContent = '';
    modalParentWrap.classList.toggle('d-none', kind === 'tags');
    folderParentTree.classList.toggle('d-none', kind !== 'folders');
    renderFolderParentTree(item.id, selectedFolderParentId);
    confirmDeleteBtn.classList.remove('d-none');
    modal.show();
  }

  async function saveModal() {
    const payload = {
      name: (modalNameInput.value || '').trim(),
      color: modalColorInput.value || (kind === 'folders' ? '#36d399' : '#59a8ff'),
      sort_order: Number(modalSortInput.value || 0),
    };

    if (!payload.name) {
      modalErrorText.textContent = '名称不能为空';
      return;
    }

    if (kind !== 'tags') {
      if (kind === 'folders') {
        payload.parent_id = selectedFolderParentId;
      } else {
        const parentId = (modalParentInput.value || '').trim();
        payload.parent_id = parentId === '' ? null : Number(parentId);
        if (parentId !== '' && !Number.isFinite(payload.parent_id)) {
          modalErrorText.textContent = '父级 ID 不合法';
          return;
        }
      }
    }

    const url = modalMode === 'create'
      ? `/files/api/${kind}/`
      : `/files/api/${kind}/${modalItemId.value}/`;
    const method = modalMode === 'create' ? 'POST' : 'PUT';

    const res = await fetch(url, {
      method,
      headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrfToken },
      body: JSON.stringify(payload),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok || !data.ok) {
      modalErrorText.textContent = data.error || (modalMode === 'create' ? '新建失败' : '保存失败');
      return;
    }

    modal.hide();
    fetchItems();
  }

  async function deleteModal() {
    const id = modalItemId.value;
    if (!id) return;

    const res = await fetch(`/files/api/${kind}/${id}/`, {
      method: 'DELETE',
      headers: { 'X-CSRFToken': csrfToken },
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok || !data.ok) {
      modalErrorText.textContent = data.error || '删除失败';
      return;
    }

    modal.hide();
    fetchItems();
  }

  function bindOps() {
    document.querySelectorAll('.edit-btn').forEach((btn) => {
      btn.addEventListener('click', () => {
        const item = items.find((entry) => String(entry.id) === String(btn.dataset.id));
        if (!item) return;
        openEditModal(item);
      });
    });

    document.querySelectorAll('.del-btn').forEach((btn) => {
      btn.addEventListener('click', () => {
        const item = items.find((entry) => String(entry.id) === String(btn.dataset.id));
        if (!item) return;
        openEditModal(item);
        modalErrorText.textContent = '点击“删除”即可移除当前条目。';
      });
    });
  }

  navBtns.forEach((btn) => {
    btn.addEventListener('click', () => {
      navBtns.forEach((node) => node.classList.remove('active'));
      btn.classList.add('active');
      kind = btn.dataset.kind;
      selectedFolderParentId = null;
      fetchItems().catch((err) => {
        body.innerHTML = `<div class="surface-note text-danger text-center">${err.message || err}</div>`;
      });
    });
  });

  let timer = null;
  searchInput.addEventListener('input', () => {
    clearTimeout(timer);
    timer = setTimeout(() => {
      fetchItems().catch((err) => {
        body.innerHTML = `<div class="surface-note text-danger text-center">${err.message || err}</div>`;
      });
    }, 220);
  });

  openCreateModalBtn.addEventListener('click', openCreateModal);
  confirmSaveBtn.addEventListener('click', saveModal);
  confirmDeleteBtn.addEventListener('click', deleteModal);
  fetchItems().catch((err) => {
    body.innerHTML = `<div class="surface-note text-danger text-center">${err.message || err}</div>`;
  });
})();
