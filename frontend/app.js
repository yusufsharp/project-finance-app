'use strict';
const $ = id => document.getElementById(id);
const roles = {viewer:'Читатель', editor:'Редактор', admin:'Администратор'};
let user, rows = [], users = [], page = 0, editing;

function element(tag, text = '') {
  const node = document.createElement(tag);
  node.textContent = text;
  return node;
}

function button(label, action) {
  const node = element('button', label);
  node.onclick = action;
  return node;
}

async function api(url, method = 'GET', data) {
  const response = await fetch(url, {
    method, headers: {'Content-Type':'application/json', 'X-Kopilka':'1'},
    body: JSON.stringify(data), signal: AbortSignal.timeout(16000)
  });
  if (response.status === 429) throw Error('Лимит запросов. Повторите через ' + response.headers.get('Retry-After') + ' с.');
  if (response.status === 401 && user) leave();
  const result = await response.json().catch(() => ({}));
  if (!response.ok) throw Error(result.error || 'Ошибка HTTP ' + response.status);
  return result;
}

window.onunhandledrejection = event => {
  event.preventDefault();
  alert(event.reason.message);
};

function submit(id, action) {
  $(id).onsubmit = async event => {
    event.preventDefault();
    const save = $(id).querySelector('.primary');
    save.disabled = true;
    try {
      await action(Object.fromEntries(new FormData($(id))));
      $(id).reset();
    } finally { save.disabled = false; }
  };
}

function leave() {
  user = null;
  rows = users = [];
  sessionStorage.clear();
  document.querySelectorAll('dialog').forEach(dialog => dialog.close());
  $('ledger').hidden = true;
  $('login').hidden = false;
  $('search').value = $('filter').value = '';
  $('period').value = 'all';
}

async function enter(account) {
  const history = await api('/operations');
  user = account;
  sessionStorage.setItem('login', '1');
  rows = history.operations;
  $('who').textContent = user.username + ' · ' + roles[user.role];
  $('manage').hidden = user.role !== 'admin';
  $('add').hidden = user.role === 'viewer';
  $('login').hidden = true;
  $('ledger').hidden = false;
  render();
}

submit('signin', async data => enter(await api('/auth/login', 'POST', data)));
$('logout').onclick = async () => { await api('/auth/logout', 'POST'); leave(); };
$('refresh').onclick = async () => enter(await api('/auth/me'));
if (sessionStorage.getItem('login')) $('refresh').click();

const cents = row => BigInt(row.amount.replace('.', ''));
function money(value) {
  const digits = (value < 0n ? -value : value).toString().padStart(3, '0');
  return (value < 0n ? '−' : '') + BigInt(digits.slice(0, -2)).toLocaleString('ru') + ',' + digits.slice(-2) + ' ₽';
}

function render(index = 0) {
  const from = new Date();
  from.setHours(0, 0, 0, 0);
  if ($('period').value === 'month') from.setDate(1);
  else from.setDate(from.getDate() - 29);
  const period = rows.filter(r => $('period').value === 'all' || new Date(r.created_at) >= from);
  const categories = new Map();
  let income = 0n, expense = 0n;
  for (const row of period) {
    if (row.kind === 'income') income += cents(row);
    else {
      expense += cents(row);
      categories.set(row.category, (categories.get(row.category) || 0n) + cents(row));
    }
  }
  $('balance').textContent = money(income - expense);
  $('income').textContent = money(income);
  $('expense').textContent = money(expense);
  $('chart').replaceChildren(categories.size ? '' : 'За этот период расходов пока нет.');
  for (const [name, sum] of [...categories].sort((a,b) => Number(b[1] - a[1]))) {
    const line = element('div');
    line.className = 'row';
    line.append(element('b', name), money(sum));
    const bar = element('meter');
    bar.value = Number(sum) / Number(expense);
    $('chart').append(line, bar);
  }
  const query = $('search').value.trim().toLowerCase();
  const kind = $('filter').value;
  const found = period.filter(r => (!kind || r.kind === kind) && r.category.toLowerCase().includes(query));
  page = Math.max(0, Math.min(index, Math.ceil(found.length / 8) - 1));
  $('prev').disabled = page === 0;
  $('next').disabled = (page + 1) * 8 >= found.length;
  $('count').textContent = 'Всего: ' + found.length + ' · страница ' + (page + 1);
  $('rows').replaceChildren(found.length ? '' : 'Нет операций по выбранным условиям.');
  for (const row of found.slice(page * 8, page * 8 + 8)) {
    const line = element('div');
    line.className = 'row';
    const name = element('b', row.category);
    name.append(element('small', new Date(row.created_at).toLocaleDateString('ru')));
    const amount = element('span', (row.kind === 'income' ? '+' : '−') + money(cents(row)));
    amount.className = row.kind;
    line.append(name, amount);
    if (user.role !== 'viewer') line.append(button('Изменить', () => edit(row)));
    if (user.role === 'admin') line.append(button('Удалить', async () => {
      if (!confirm('Удалить ' + row.category + ' на ' + money(cents(row)) + '?')) return;
      await api('/operations/' + row.id, 'DELETE');
      rows = rows.filter(item => item.id !== row.id);
      render(page);
    }));
    $('rows').append(line);
  }
}

for (const id of ['period','filter','search']) $(id).oninput = () => render();
$('prev').onclick = () => render(page - 1);
$('next').onclick = () => render(page + 1);
document.querySelectorAll('.close').forEach(b => b.onclick = () => b.closest('dialog').close());

function edit(row) {
  editing = row;
  $('title').textContent = row ? 'Изменить операцию' : 'Новая операция';
  $('edit').reset();
  if (row) for (const key of ['amount','kind','category']) $('edit').elements[key].value = row[key];
  $('entry').showModal();
}
$('add').onclick = () => edit();
submit('edit', async data => {
  data.amount = data.amount.replace(',', '.');
  const saved = editing ? await api('/operations/' + editing.id, 'PUT', data) : await api('/operations', 'POST', data);
  if (editing) rows = rows.map(r => r.id === saved.id ? saved : r);
  else rows.unshift(saved);
  $('entry').close();
  render(editing ? page : 0);
});

for (const key in roles) $('roles').add(new Option(roles[key], key));
function showUsers() {
  $('list').replaceChildren();
  for (const account of users) {
    const line = element('div');
    line.className = 'row';
    line.append(element('b', account.username));
    if (account.id === user.id || account.username === 'admin') line.append(roles[account.role]);
    else {
      const url = '/users/' + account.id;
      const select = $('roles').cloneNode(true);
      select.removeAttribute('id');
      select.value = account.role;
      select.onchange = async () => {
        try { await api(url, 'PUT', {role:select.value}); account.role = select.value; }
        finally { select.value = account.role; }
      };
      line.append(select, button('Удалить', async () => {
        if (!confirm('Удалить пользователя ' + account.username + '?')) return;
        await api(url, 'DELETE');
        users = users.filter(u => u.id !== account.id);
        showUsers();
      }));
    }
    $('list').append(line);
  }
}
$('manage').onclick = async () => {
  users = (await api('/users')).users;
  showUsers();
  $('accounts').showModal();
};
submit('newuser', async data => {
  users.push(await api('/users','POST',data));
  showUsers();
});
