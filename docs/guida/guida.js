const slides = [...document.querySelectorAll('.slide')];
const topics = document.querySelector('#topics');
const previous = document.querySelector('#previous');
const next = document.querySelector('#next');
const position = document.querySelector('#position');
let current = 0;

for (const slide of slides) {
  topics.add(new Option(slide.querySelector('h2').textContent, slide.id));
}
document.querySelector('.navigation').hidden = false;

function show(index) {
  current = Math.max(0, Math.min(index, slides.length - 1));
  slides.forEach((slide, i) => { slide.hidden = i !== current; });
  topics.selectedIndex = current;
  previous.disabled = current === 0;
  next.disabled = current === slides.length - 1;
  position.textContent = `${current + 1} / ${slides.length}`;
}

function followHash() {
  const match = slides.findIndex(slide => '#' + slide.id === location.hash);
  show(match < 0 ? 0 : match);
}

function navigate(index) {
  const slide = slides[index];
  if (!slide) return;
  if (index !== current) history.pushState(null, '', '#' + slide.id);
  show(index);
  slide.querySelector('h2').focus({ preventScroll: true });
}

previous.addEventListener('click', () => navigate(current - 1));
next.addEventListener('click', () => navigate(current + 1));
topics.addEventListener('change', () => navigate(topics.selectedIndex));
window.addEventListener('hashchange', followHash);
window.addEventListener('popstate', followHash);
document.addEventListener('keydown', event => {
  if (event.altKey || event.ctrlKey || event.metaKey ||
      event.target.closest('button, select, input, textarea, a')) return;
  const direction = { ArrowLeft: -1, ArrowRight: 1 }[event.key];
  if (direction) {
    event.preventDefault();
    navigate(current + direction);
  }
});

followHash();
