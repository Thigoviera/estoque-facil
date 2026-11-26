/* EstoqueFácil - comportamento no navegador (JavaScript puro).
 *
 * 1. Pede confirmação antes de enviar formulários de exclusão.
 * 2. Na tela de movimentação, mostra o saldo do produto escolhido e avisa,
 *    antes do envio, quando a saída é maior que o saldo. O aviso é só uma
 *    ajuda ao usuário: a regra é validada de novo no servidor (services.py).
 */
(function () {
  "use strict";

  // 1. Confirmação de exclusão: <form data-confirmar="mensagem">
  document.querySelectorAll("form[data-confirmar]").forEach(function (form) {
    form.addEventListener("submit", function (evento) {
      if (!window.confirm(form.dataset.confirmar)) {
        evento.preventDefault();
      }
    });
  });

  // 2. Saldo e aviso na tela de movimentação
  var form = document.getElementById("form-movimentacao");
  if (!form) return;

  var produto = form.querySelector("#produto_id");
  var quantidade = form.querySelector("#quantidade");
  var textoSaldo = form.querySelector("#saldo-atual");
  var aviso = form.querySelector("#aviso-saldo");

  function opcaoSelecionada() {
    return produto.options[produto.selectedIndex];
  }

  function tipoSelecionado() {
    var marcado = form.querySelector("input[name=tipo]:checked");
    return marcado ? marcado.value : "";
  }

  function atualizar() {
    var opcao = opcaoSelecionada();
    if (!opcao || !opcao.value) {
      textoSaldo.textContent = "";
      aviso.hidden = true;
      return;
    }
    var saldo = parseInt(opcao.dataset.saldo, 10);
    var unidade = opcao.dataset.unidade;
    textoSaldo.textContent = "Saldo atual: " + saldo + " " + unidade;

    var qtd = parseInt(quantidade.value, 10);
    if (tipoSelecionado() === "saida" && qtd > saldo) {
      aviso.textContent = "Atenção: a saída (" + qtd + ") é maior que o saldo (" + saldo + ").";
      aviso.hidden = false;
    } else {
      aviso.hidden = true;
    }
  }

  produto.addEventListener("change", atualizar);
  quantidade.addEventListener("input", atualizar);
  form.querySelectorAll("input[name=tipo]").forEach(function (radio) {
    radio.addEventListener("change", atualizar);
  });
  atualizar();
})();
