document.addEventListener('submit', event => {
  const hint = event.submitter?.dataset.confirm;
  if (hint && !window.confirm(hint)) event.preventDefault();
});
