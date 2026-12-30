const contador = document.querySelector("#contador");
const botao = document.querySelector("#botao");
let total = 0;

botao.addEventListener("click", () => {
  total++;
  contador.textContent = total;
});
