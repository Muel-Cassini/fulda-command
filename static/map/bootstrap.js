import('./demo.js').catch(error=>{const status=document.querySelector('#status');status.classList.add('error');status.textContent='地图加载失败：'+error.message;});
