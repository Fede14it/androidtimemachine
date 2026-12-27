// Runs before the first paint. A separate file, because the content security policy forbids inline scripts.
if (localStorage.getItem('atm-theme') === 'light') document.documentElement.classList.remove('dark')
