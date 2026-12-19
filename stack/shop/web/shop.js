'use strict';

const $ = selector => document.querySelector(selector);
const money = cents => (cents/100).toLocaleString('en-US', {
  style: 'currency', currency: 'USD', minimumFractionDigits: cents%100 ? 2 : 0
});
const saved = new Set();
const key = 'guitar-co-favorites';
let catalog = [], category = '', onlySaved = false, loaded = false;
try {
  for (const sku of JSON.parse(localStorage.getItem(key) || '[]')) saved.add(sku);
} catch { /* Memory-only favorites work even when storage is blocked. */ }

function updateFavorites() {
  $('#total').textContent = catalog.filter(g => saved.has(g.sku)).length;
  $('#saved').setAttribute('aria-pressed', String(onlySaved));
  for (const button of document.querySelectorAll('.favorite')) {
    const on = saved.has(button.dataset.sku);
    button.setAttribute('aria-pressed', String(on));
    if (button.querySelector('span')) {
      button.querySelector('span').textContent = on ? 'Saved to collection' : 'Save guitar';
    }
  }
}

function bindInstrument(el, guitar) {
  const {sku, name, category, color, price_cents} = guitar;
  el.dataset.sku = sku;
  const image = el.querySelector('img');
  image.src = '/assets/' + sku + '.svg';
  image.alt = name + ' in ' + color;
  el.querySelector('.price').textContent = money(price_cents);
  el.querySelector('.finish').textContent = category + ' · ' + color;
  const button = el.querySelector('.favorite');
  button.dataset.sku = sku;
  button.setAttribute('aria-label', 'Save ' + name);
  button.onclick = () => {
    if (saved.has(sku)) saved.delete(sku);
    else saved.add(sku);
    try { localStorage.setItem(key, JSON.stringify(Array.from(saved))); } catch {}
    if (onlySaved && !$('#collection').hidden) showProducts();
    else updateFavorites();
  };
}

function showProducts() {
  const query = $('#query').value.toLowerCase().trim();
  const items = catalog.filter(g =>
    (!onlySaved || saved.has(g.sku)) &&
    (!category || category === g.category) &&
    [g.sku, g.name, g.category, g.color, ...g.specs].join(' ').toLowerCase().includes(query)
  );
  const sort = $('#sort').value;
  if (sort === 'low') items.sort((a,b) => a.price_cents - b.price_cents);
  if (sort === 'high') items.sort((a,b) => b.price_cents - a.price_cents);
  if (sort === 'stock') items.sort((a,b) => b.stock - a.stock);
  $('#summary').textContent = items.length + (items.length === 1 ? ' guitar' : ' guitars');
  for (const button of $('#categories').children) {
    button.setAttribute('aria-pressed', String(button.dataset.category === category));
  }
  $('#feature').hidden = onlySaved || !!query || !!category || !catalog.some(g => g.sku === 'GC-01');
  $('#grid').replaceChildren(...items.map(guitar => {
    const card = $('#card').content.firstElementChild.cloneNode(true);
    bindInstrument(card, guitar);
    card.querySelector('h2').textContent = guitar.name;
    card.querySelector('.open').href = '/guitars/' + guitar.sku;
    card.querySelector('.badge').hidden = guitar.stock > 0;
    return card;
  }));
  $('#empty').hidden = items.length > 0;
  const noneSaved = onlySaved && !catalog.some(g => saved.has(g.sku));
  $('#empty h2').textContent = noneSaved ? 'No saved guitars yet' : 'No matching guitars';
  $('#empty p').textContent = noneSaved ? 'Select the heart on a guitar to save it here.' : 'Try a different name, color or category.';
  updateFavorites();
}

function showDetails(guitar) {
  const view = $('#item').content.cloneNode(true);
  const item = view.querySelector('article');
  bindInstrument(item, guitar);
  item.querySelector('h1').textContent = guitar.name;
  item.querySelector('.label').textContent = 'Guitar Co.  /  ' + guitar.sku;
  const stock = item.querySelector('.stock');
  stock.textContent = guitar.stock ? guitar.stock + ' in stock' : 'Sold out';
  stock.classList.toggle('unavailable', !guitar.stock);
  for (const spec of guitar.specs) {
    const li = document.createElement('li');
    li.textContent = spec;
    item.querySelector('ul').append(li);
  }
  $('#detail').replaceChildren(view);
  $('#detail').hidden = false;
  updateFavorites();
  $('#detail h1').focus({preventScroll:true});
}

function navigate() {
  if (!loaded) return;
  $('#collection').hidden = $('#detail').hidden = $('#status').hidden = true;
  if (location.pathname === '/') {
    document.title = 'Guitar Co. — The collection';
    $('#collection').hidden = false;
    showProducts();
  } else {
    const guitar = catalog.find(g => location.pathname === '/guitars/' + g.sku);
    if (guitar) {
      document.title = guitar.name + ' — Guitar Co.';
      showDetails(guitar);
    } else {
      document.title = 'Guitar unavailable — Guitar Co.';
      $('#status').hidden = false;
      $('#status h2').textContent = 'Guitar unavailable';
      $('#status p').textContent = 'This guitar is no longer in the collection.';
      $('#retry').hidden = false;
      $('#retry').textContent = 'Back to guitars';
      $('#retry').onclick = reset;
    }
  }
}

function returnToCollection() {
  if (location.pathname !== '/') history.pushState({}, '', '/');
  navigate();
}

function reset() {
  onlySaved = false;
  category = '';
  $('#query').value = '';
  $('#sort').value = 'featured';
  returnToCollection();
  window.scrollTo(0,0);
}

document.addEventListener('click', event => {
  const link = event.target.closest('a');
  if (!link || link.pathname === '/employee' || !loaded || event.defaultPrevented || event.ctrlKey || event.metaKey ||
      event.shiftKey || event.altKey || event.button !== 0) return;
  event.preventDefault();
  if (link.id === 'home') return reset();
  if (link.classList.contains('back')) {
    if (history.state?.fromGrid) history.back();
    else reset();
    return;
  }
  history.replaceState({y:scrollY}, '', location.href);
  history.pushState({fromGrid:true}, '', link.href);
  navigate();
  window.scrollTo(0,0);
});
window.addEventListener('popstate', () => {
  navigate();
  window.scrollTo(0, history.state?.y || 0);
});
$('#saved').onclick = () => {
  category = '';
  $('#query').value = '';
  onlySaved = !onlySaved;
  returnToCollection();
};
$('#reset').onclick = reset;
$('#sort').onchange = showProducts;
$('#query').oninput = () => {
  if (location.pathname !== '/') { category = ''; onlySaved = false; }
  returnToCollection();
};

async function load() {
  $('#retry').hidden = true;
  $('#status h2').textContent = 'Loading the collection…';
  $('#status p').textContent = '';
  try {
    const response = await fetch('/api/guitars', {cache:'no-store',signal:AbortSignal.timeout(12000)});
    if (!response.ok) throw new Error();
    const guitars = await response.json();
    if (!Array.isArray(guitars) || guitars.some(g =>
        !/^GC-0[1-6]$/.test(g.sku) || !Number.isInteger(g.price_cents) ||
        !Number.isInteger(g.stock) || !Array.isArray(g.specs))) throw new Error();
    catalog = guitars;
    const featured = catalog.find(g => g.sku === 'GC-01');
    if (featured) $('#featuredName').textContent = featured.name;
    const categories = ['', ...new Set(catalog.map(g => g.category))];
    $('#categories').replaceChildren(...categories.map(name => {
      const button = document.createElement('button');
      button.textContent = name || 'All guitars';
      button.dataset.category = name;
      button.onclick = () => {category = name;showProducts();};
      return button;
    }));
    loaded = true;
    navigate();
  } catch {
    $('#status h2').textContent = 'The collection is unavailable';
    $('#status p').textContent = 'Check your connection and try again.';
    $('#retry').hidden = false;
    $('#retry').onclick = load;
  }
}
load();
