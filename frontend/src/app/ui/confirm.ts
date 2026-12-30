// A yes-or-no question in the app's own dialog. Escape and Cancel both mean no.
export function ask(question: string, action: string): Promise<boolean> {
  const dialog = document.createElement('dialog');
  dialog.className = 'ask';
  const form = document.createElement('form');
  form.method = 'dialog';
  const text = document.createElement('p');
  text.textContent = question;
  const no = Object.assign(document.createElement('button'), { value: '', textContent: 'Cancel', autofocus: true });
  const yes = Object.assign(document.createElement('button'), { value: 'yes', textContent: action, className: 'primary' });
  form.append(text, no, yes);
  dialog.append(form);
  document.body.append(dialog);
  dialog.showModal();
  return new Promise((done) =>
    dialog.addEventListener('close', () => {
      dialog.remove();
      done(dialog.returnValue === 'yes');
    }),
  );
}
