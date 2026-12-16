'use strict';
const $ = (id) => document.getElementById(id);
const state = { operations: [], users: [], page: 1, loaded: false, loading: false, editing: null, deleting: null, saving: false, deletingBusy: false };
let currentUser;
const roles = { viewer: 'Читатель', editor: 'Редактор', admin: 'Администратор' };
const can = action => currentUser?.permissions.includes(action);
const PAGE_SIZE = 8;
const currency = new Intl.NumberFormat('ru-RU', { style: 'currency', currency: 'RUB', maximumFractionDigits: 2 });
// API amounts are decimal strings. Sum integer kopecks, including for large ledgers.
function cents(row) {
  const [whole, fraction = ''] = row.amount.split('.');
  return BigInt(whole) * 100n + BigInt(fraction.padEnd(2, '0'));
}
function money(value) {
  const digits = (value < 0n ? -value : value).toString().padStart(3, '0');
  return currency.format(`${value < 0n ? '-' : ''}${digits.slice(0, -2)}.${digits.slice(-2)}`);
}
const dateFormatter = new Intl.DateTimeFormat('ru-RU', { day: 'numeric', month: 'short' });
const longDateFormatter = new Intl.DateTimeFormat('ru-RU', { day: 'numeric', month: 'long', year: 'numeric', hour: '2-digit', minute: '2-digit' });
let toastTimer;
let lastFocused;

function element(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}
function icon(name) {
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  const use = document.createElementNS('http://www.w3.org/2000/svg', 'use');
  use.setAttribute('href', '#i-' + name);
  svg.setAttribute('aria-hidden', 'true');
  svg.append(use);
  return svg;
}
function notify(message) {
  clearTimeout(toastTimer);
  $('toast').textContent = message;
  $('toast').hidden = false;
  toastTimer = setTimeout(() => { $('toast').hidden = true; }, 4000);
}
async function api(path, options = {}) {
  const user = currentUser;
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 18000);
  try {
    const response = await fetch(path, { ...options, signal: controller.signal, headers: { 'Content-Type': 'application/json', 'X-Kopilka': '1', ...options.headers }, cache: 'no-store' });
    const result = await response.json().catch(() => ({}));
    if (user !== currentUser) throw new Error('Сеанс уже изменился.');
    if (response.status === 401 && user) {
      leave();
      showError('login-error', new Error('Сеанс завершён. Войдите снова.'));
    }
    if (response.status === 429) {
      const delay = Number(response.headers.get('Retry-After'));
      const wait = Number.isInteger(delay) && delay > 0 ? `через ${delay} с` : 'через минуту';
      throw new Error(`Слишком много запросов. Повторите ${wait}.`);
    }
    if (!response.ok) throw new Error(result.error || 'Сервис временно недоступен. Повторите попытку.');
    return result;
  } catch (error) {
    if (error.name === 'AbortError') throw new Error('Сервис не ответил вовремя. Обновите список перед повторной записью.');
    if (error instanceof TypeError) throw new Error('Нет связи с сервером. Проверьте соединение и повторите попытку.');
    throw error;
  } finally { clearTimeout(timeout); }
}
async function load() {
  if (state.loading) return false;
  const user = currentUser;
  state.loading = true;
  // Don't let an older list response overwrite a concurrent edit.
  $('add-operation').disabled = $('empty-add').disabled = true;
  $('operation-rows').inert = true;
  $('refresh').disabled = true;
  $('sync-status').textContent = 'Обновляем данные';
  try {
    const result = await api('/operations');
    state.operations = result.operations;
    state.loaded = true;
    $('load-error').hidden = true;
    $('sync-status').classList.remove('offline');
    $('sync-status').replaceChildren(element('span'), document.createTextNode('Данные обновлены'));
    render();
    return true;
  } catch (error) {
    if (user !== currentUser) return false;
    $('load-error').hidden = false;
    $('load-error').querySelector('span').textContent = error.message;
    $('sync-status').classList.add('offline');
    $('sync-status').replaceChildren(element('span'), document.createTextNode(state.loaded ? 'Данные могут быть устаревшими' : 'Нет связи с сервером'));
    if (!state.loaded) {
      $('results-count').textContent = 'Не удалось загрузить данные';
      $('income-count').textContent = 'Данные недоступны';
      $('expense-count').textContent = 'Данные недоступны';
      $('stats').setAttribute('aria-busy', 'false');
      $('category-bars').replaceChildren(element('p', 'panel-caption', 'Данные пока недоступны. Повторите загрузку.'));
    }
    return false;
  } finally {
    if (user === currentUser) {
      state.loading = false;
      $('refresh').disabled = false;
      $('loading').hidden = true;
      $('add-operation').disabled = $('empty-add').disabled = !state.loaded;
      $('operation-rows').inert = false;
    }
  }
}
function periodRows() {
  const period = $('period').value;
  const now = new Date();
  let from;
  if (period === 'month') from = new Date(now.getFullYear(), now.getMonth(), 1);
  else if (period === '30days') { from = new Date(now); from.setDate(now.getDate() - 29); from.setHours(0, 0, 0, 0); }
  return state.operations.filter((row) => !from || (new Date(row.created_at) >= from && new Date(row.created_at) <= now));
}
function setTotal(id, value) {
  const label = $(id);
  const text = money(value);
  label.textContent = text;
  label.dataset.size = text.length > 14 ? 'long' : text.length > 9 ? 'medium' : 'short';
}
function render() {
  const rows = periodRows();
  const incomes = rows.filter((r) => r.kind === 'income');
  const expenses = rows.filter((r) => r.kind === 'expense');
  const income = incomes.reduce((sum, r) => sum + cents(r), 0n);
  const expense = expenses.reduce((sum, r) => sum + cents(r), 0n);
  setTotal('balance', income - expense);
  setTotal('income', income);
  setTotal('expense', expense);
  $('income-count').textContent = `${incomes.length} ${plural(incomes.length)} за период`;
  $('expense-count').textContent = `${expenses.length} ${plural(expenses.length)} за период`;
  $('stats').setAttribute('aria-busy', 'false');
  $('nav-count').textContent = state.operations.length;
  const byCategory = new Map();
  for (const row of expenses) byCategory.set(row.category, (byCategory.get(row.category) || 0n) + cents(row));
  let categories = [...byCategory.entries()].sort((a, b) => Number(b[1] - a[1]));
  if (categories.length > 5) categories = [...categories.slice(0, 4), ['Остальные категории', categories.slice(4).reduce((sum, [, amount]) => sum + amount, 0n)]];
  $('category-bars').replaceChildren();
  for (const [name, amount] of categories) {
    const block = element('div');
    const line = element('div', 'category-line');
    const label = element('span', '', name);
    label.title = name;
    line.append(label, element('strong', '', money(amount)));
    const meter = element('meter', 'category-meter');
    meter.min = 0; meter.max = Number(expense); meter.value = Number(amount);
    meter.setAttribute('aria-label', `${name}: ${money(amount)}, ${Math.round(meter.value / meter.max * 100)}% расходов`);
    block.append(line, meter);
    $('category-bars').append(block);
  }
  if (!categories.length) $('category-bars').append(element('p', 'panel-caption', 'Пока нет расходов за этот период. Добавьте первую покупку, чтобы увидеть распределение.'));
  $('category-total').textContent = money(expense);
  renderTable(rows);
}
function plural(count) {
  if (count % 10 === 1 && count % 100 !== 11) return 'операция';
  if ([2, 3, 4].includes(count % 10) && ![12, 13, 14].includes(count % 100)) return 'операции';
  return 'операций';
}
function renderTable(period = periodRows()) {
  const query = $('search').value.trim().toLocaleLowerCase('ru-RU');
  const kind = $('kind-filter').value;
  const rows = period.filter((r) => (kind === 'all' || r.kind === kind) && r.category.toLocaleLowerCase('ru-RU').includes(query));
  state.page = Math.min(state.page, Math.max(1, Math.ceil(rows.length / PAGE_SIZE)));
  const start = (state.page - 1) * PAGE_SIZE;
  $('operation-rows').replaceChildren();
  for (const row of rows.slice(start, start + PAGE_SIZE)) {
    const tr = element('tr');
    const main = element('td');
    const name = element('div', 'operation-name');
    const badge = element('span', 'operation-icon ' + row.kind);
    badge.append(icon('arrow'));
    const copy = element('div', 'operation-copy');
    const category = element('strong', '', row.category);
    category.title = row.category;
    copy.append(category, element('small', '', row.kind === 'income' ? 'Доход' : 'Расход'));
    name.append(badge, copy); main.append(name);
    const date = new Date(row.created_at);
    const dateCell = element('td', 'date-cell', dateFormatter.format(date));
    dateCell.title = longDateFormatter.format(date);
    const amountCell = element('td', 'amount-cell operation-amount ' + row.kind, `${row.kind === 'income' ? '+' : '−'} ${money(cents(row))}`);
    const actionsCell = element('td');
    const actions = element('div', 'row-actions');
    const edit = element('button', 'icon-button');
    edit.append(icon('edit')); edit.title = 'Редактировать';
    edit.setAttribute('aria-label', 'Редактировать: ' + row.category);
    edit.addEventListener('click', () => openForm(row));
    const remove = element('button', 'icon-button remove');
    remove.append(icon('trash')); remove.title = 'Удалить';
    remove.setAttribute('aria-label', 'Удалить: ' + row.category);
    remove.addEventListener('click', () => openDelete(row));
    if (can('write')) actions.append(edit);
    if (can('delete')) actions.append(remove);
    actionsCell.append(actions);
    tr.append(main, dateCell, amountCell, actionsCell);
    $('operation-rows').append(tr);
  }
  $('results-count').textContent = `${rows.length} ${plural(rows.length)}${query || kind !== 'all' ? ' по вашим условиям' : ' за выбранный период'}`;
  $('empty-state').hidden = rows.length > 0;
  const first = state.operations.length === 0;
  $('empty-title').textContent = first ? 'Начнём с первой операции' : 'Ничего не нашлось';
  $('empty-text').textContent = first ? 'Добавьте доход или расход — здесь появится ваша история.' : 'Попробуйте другую категорию, тип операции или период.';
  $('empty-add').hidden = !first || !can('write');
  if (first && !can('write')) {
    $('empty-title').textContent = 'Операций пока нет';
    $('empty-text').textContent = 'Когда редактор добавит записи, они появятся здесь.';
  }
  $('pagination').hidden = !rows.length;
  $('page-description').textContent = `${start + 1}–${Math.min(start + PAGE_SIZE, rows.length)} из ${rows.length}`;
  $('previous').disabled = state.page <= 1;
  $('next').disabled = start + PAGE_SIZE >= rows.length;
}
function setView() {
  const view = location.hash === '#operations' ? 'operations' : 'overview';
  document.body.classList.toggle('operations-view', view === 'operations');
  for (const link of document.querySelectorAll('[data-view]')) {
    link.classList.toggle('active', link.dataset.view === view);
    if (link.dataset.view === view) link.setAttribute('aria-current', 'page');
    else link.removeAttribute('aria-current');
  }
  $('breadcrumb-view').textContent = view === 'overview' ? 'Обзор' : 'Операции';
  $('page-title').replaceChildren(document.createTextNode(view === 'overview' ? 'Деньги под контролем' : 'Каждая операция на виду'), element('span', '', '.'));
  $('page-subtitle').textContent = view === 'overview' ? 'Всё, что нужно знать о ваших финансах, — здесь.'
    : can('write') ? 'Добавляйте, редактируйте и находите нужные записи.' : 'Ищите записи по категории, типу и периоду.';
  // The selected period remains visible in both views to explain filtered results.
  $('overview').classList.toggle('table-period', view === 'operations');
}
function openForm(row = null) {
  lastFocused = document.activeElement;
  state.editing = row;
  $('operation-form').reset();
  $('amount-input').setCustomValidity('');
  $('category-input').setCustomValidity('');
  $('form-error').hidden = true;
  $('dialog-title').textContent = row ? 'Редактировать операцию' : 'Новая операция';
  $('save-operation').textContent = row ? 'Сохранить изменения' : 'Добавить операцию';
  $('operation-form').elements.kind.value = row ? row.kind : 'expense';
  $('amount-input').value = row ? row.amount : '';
  $('category-input').value = row ? row.category : '';
  $('operation-dialog').querySelector('.form-hint').textContent = row ? 'Дата исходной операции останется прежней.' : 'Дата операции сохранится автоматически.';
  $('operation-dialog').showModal();
  $('amount-input').focus();
}
function closeForm() { if (!state.saving) $('operation-dialog').close(); }
$('operation-form').addEventListener('submit', async (event) => {
  event.preventDefault();
  if (state.saving) return;
  const data = new FormData(event.currentTarget);
  // Some browsers silently discard a comma typed into a number input.
  const amount = data.get('amount').trim().replace(',', '.');
  if (!/^\d{1,12}(?:\.\d{1,2})?$/.test(amount) || Number(amount) <= 0) {
    $('amount-input').setCustomValidity('Введите положительную сумму меньше триллиона, например 123,45.');
    $('amount-input').reportValidity();
    return;
  }
  const payload = { amount, category: data.get('category').trim(), kind: data.get('kind') };
  if (!payload.category) { $('category-input').setCustomValidity('Введите название категории'); $('category-input').reportValidity(); return; }
  state.saving = true;
  const editing = state.editing;
  const button = $('save-operation');
  const original = button.textContent;
  button.disabled = true; button.textContent = 'Сохраняем…';
  $('form-error').hidden = true;
  for (const input of $('operation-form').querySelectorAll('input')) input.disabled = true;
  try {
    const row = await api(editing ? '/operations/' + editing.id : '/operations', { method: editing ? 'PUT' : 'POST', body: JSON.stringify(payload) });
    // The API returns the complete saved row. Refresh is explicit for other users' edits.
    state.operations = [row, ...state.operations.filter((r) => r.id !== row.id)].sort((a, b) => b.created_at.localeCompare(a.created_at) || b.id.localeCompare(a.id));
    if (!editing) state.page = 1;
    render();
    $('operation-dialog').close();
    notify(editing ? 'Изменения сохранены' : 'Операция добавлена');
  } catch (error) { $('form-error').textContent = error.message; $('form-error').hidden = false; }
  finally {
    state.saving = false; button.disabled = false; button.textContent = original;
    for (const input of $('operation-form').querySelectorAll('input')) input.disabled = false;
  }
});
for (const id of ['amount-input', 'category-input']) $(id).addEventListener('input', () => $(id).setCustomValidity(''));
function openDelete(row) {
  state.deleting = row; lastFocused = document.activeElement;
  $('delete-description').textContent = `${row.category} · ${money(cents(row))}. Запись будет удалена без возможности отмены.`;
  $('delete-error').hidden = true;
  $('delete-dialog').showModal();
}
$('confirm-delete').addEventListener('click', async () => {
  if (state.deletingBusy) return;
  state.deletingBusy = true; $('confirm-delete').disabled = true;
  $('delete-error').hidden = true;
  try {
    const id = state.deleting.id;
    await api('/operations/' + id, { method: 'DELETE' });
    state.operations = state.operations.filter((r) => r.id !== id);
    render(); $('delete-dialog').close(); notify('Операция удалена');
  } catch (error) { $('delete-error').textContent = error.message; $('delete-error').hidden = false; }
  finally { state.deletingBusy = false; $('confirm-delete').disabled = false; }
});
$('cancel-delete').addEventListener('click', () => { if (!state.deletingBusy) $('delete-dialog').close(); });
$('delete-dialog').addEventListener('cancel', (e) => { if (state.deletingBusy) e.preventDefault(); });
$('operation-dialog').addEventListener('cancel', (e) => { if (state.saving) e.preventDefault(); });
for (const dialog of [$('operation-dialog'), $('delete-dialog')]) dialog.addEventListener('close', () => {
  const target = lastFocused && lastFocused.isConnected ? lastFocused : $('add-operation');
  target.focus();
});
$('add-operation').addEventListener('click', () => openForm());
$('empty-add').addEventListener('click', () => openForm());
$('close-dialog').addEventListener('click', closeForm);
$('cancel-dialog').addEventListener('click', closeForm);
$('refresh').addEventListener('click', load);
$('retry').addEventListener('click', load);
for (const id of ['period', 'kind-filter', 'search']) $(id).addEventListener(id === 'search' ? 'input' : 'change', () => { state.page = 1; if (state.loaded) render(); });
$('previous').addEventListener('click', () => { state.page--; renderTable(); });
$('next').addEventListener('click', () => { state.page++; renderTable(); });
window.addEventListener('hashchange', setView);
$('today').textContent = new Intl.DateTimeFormat('ru-RU', { day: 'numeric', month: 'long', year: 'numeric' }).format(new Date());
$('year').textContent = new Date().getFullYear();

function enter(user) {
  currentUser = user;
  $('signin').hidden = true;
  $('ledger').hidden = false;
  $('account-name').textContent = user.username;
  $('initial').textContent = user.username[0].toUpperCase();
  $('account-role').textContent = roles[user.role];
  $('manage-users').hidden = !can('users');
  $('add-operation').hidden = !can('write');
  $('logout').title = user.username + ' · ' + roles[user.role];
  setView();
  load();
}
function leave() {
  // Return to the sign-in form without spending another four requests on a page reload.
  currentUser = null;
  for (const dialog of document.querySelectorAll('dialog[open]')) dialog.close();
  for (const form of document.forms) form.reset();
  Object.assign(state, {operations: [], users: [], page: 1, loaded: false, loading: false, editing: null, deleting: null});
  for (const id of ['users-list', 'operation-rows', 'category-bars', 'delete-description', 'account-name', 'initial', 'account-role']) {
    $(id).replaceChildren();
  }
  for (const id of ['income', 'expense', 'balance', 'income-count', 'expense-count', 'category-total', 'nav-count', 'results-count']) {
    $(id).textContent = '—';
  }
  for (const id of ['toast', 'empty-state', 'pagination', 'load-error', 'login-error', 'ledger']) $(id).hidden = true;
  $('search').value = '';
  $('period').value = $('kind-filter').value = 'all';
  $('loading').hidden = false;
  $('stats').setAttribute('aria-busy', 'true');
  $('signin').hidden = false;
  history.replaceState(null, '', '/');
  $('login-form').elements.username.focus();
}
function showError(id, error) {
  $(id).textContent = error.message;
  $(id).hidden = false;
}
$('login-form').addEventListener('submit', async event => {
  event.preventDefault();
  const form = event.currentTarget;
  const button = form.querySelector('button');
  button.disabled = true;
  $('login-error').hidden = true;
  try {
    const user = await api('/auth/login', {method: 'POST', body: JSON.stringify(Object.fromEntries(new FormData(form)))});
    form.reset();
    enter(user);
  } catch (error) {
    showError('login-error', error);
  } finally { button.disabled = false; }
});
$('logout').addEventListener('click', async () => {
  $('logout').disabled = true;
  try {
    await api('/auth/logout', {method: 'POST'});
    leave();
  } catch (error) { notify(error.message); }
  finally { $('logout').disabled = false; }
});

function renderUsers() {
  const list = $('users-list');
  list.replaceChildren();
  for (const user of state.users) {
    const row = element('div', 'access-row');
    const name = element('strong', '', user.username);
    name.title = user.username;
    row.append(name);
    if (user.id === currentUser.id || user.username === 'admin') {
      row.append(element('span', '', roles[user.role] + (user.id === currentUser.id ? ' · вы' : '')));
    } else {
      const role = element('select');
      role.setAttribute('aria-label', 'Роль ' + user.username);
      for (const [value, label] of Object.entries(roles)) role.add(new Option(label, value));
      role.value = user.role;
      role.addEventListener('change', async () => {
        if (!confirm('Изменить роль ' + user.username + '? Потребуется повторный вход.')) {
          role.value = user.role; return;
        }
        role.disabled = true;
        await updateUsers('/users/' + user.id, 'PUT', {role: role.value}, 'Роль изменена');
        role.value = user.role;
        role.disabled = false;
      });
      const remove = element('button', 'icon-button remove');
      remove.append(icon('trash'));
      remove.setAttribute('aria-label', 'Удалить пользователя ' + user.username);
      remove.addEventListener('click', () => {
        if (confirm('Удалить пользователя ' + user.username + '? Общие операции сохранятся.')) {
          updateUsers('/users/' + user.id, 'DELETE', null, 'Пользователь удалён');
        }
      });
      row.append(role, remove);
    }
    list.append(row);
  }
}
async function updateUsers(path, method, data, message) {
  $('users-error').hidden = true;
  $('users-message').textContent = '';
  try {
    const result = await api(path, {method, body: data ? JSON.stringify(data) : undefined});
    state.users = state.users.filter(user => user.id !== (result.deleted || result.id));
    if (method !== 'DELETE') {
      state.users.push(result);
      state.users.sort((a, b) => a.username.localeCompare(b.username));
    }
    if (method === 'POST') $('create-user').reset();
    $('users-message').textContent = message;
    renderUsers();
  } catch (error) { showError('users-error', error); }
}
$('manage-users').addEventListener('click', async () => {
  $('users-error').hidden = true;
  $('users-message').textContent = '';
  $('users-list').replaceChildren();
  $('create-user').inert = true;
  $('users-dialog').showModal();
  try {
    state.users = (await api('/users')).users;
    renderUsers();
    $('create-user').inert = false;
  } catch (error) { showError('users-error', error); }
});
$('close-users').addEventListener('click', () => $('users-dialog').close());
$('users-dialog').addEventListener('close', () => $('create-user').reset());
$('create-user').addEventListener('submit', async event => {
  event.preventDefault();
  const form = event.currentTarget;
  const button = form.querySelector('button');
  button.disabled = true;
  await updateUsers('/users', 'POST', Object.fromEntries(new FormData(form)), 'Пользователь создан');
  button.disabled = false;
});
api('/auth/me').then(enter).catch(error => {
  if (!currentUser && error.message !== 'Войдите в Копилку.') showError('login-error', error);
});
