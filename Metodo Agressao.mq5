//+--------------------------------------------------------------------------------------------------------------------------------------------+
//|                                                    AGGRESSION_EA.mq5                                                                       |
//|                                         Copyright 2024, Moacir Fernandes da Cruz                                                           |
//|                         EA baseado em Agressão Líquida (Net Aggression) + Filtros MA + ADX + Inclinação                                     |
//+--------------------------------------------------------------------------------------------------------------------------------------------+
#property copyright "Moacir Fernandes da Cruz"
#property link      "https://www.mql5.com"
#property version   "3.02"
#property description "EA de Agressão Líquida por volume: Filtros combinados (MA + ADX) + Anti-Consolidação + Inclinação MA"
#include <Trade\trade.mqh>

//+--------------------------------------------------------------------------------------------------------------------------------------------+
//| INPUTS - GERENCIAMENTO DE POSIÇÃO                                                                                                          |
//+--------------------------------------------------------------------------------------------------------------------------------------------+
input group "========== GERENCIAMENTO DE POSIÇÃO =========="
input int      MagicNumber          = 200002;   // Magic Number único
input double   Volume               = 1.0;      // Volume (contratos)
input double   StopLossPontos       = 260.0;     // Stop Loss (pontos do ativo)
input double   TakeProfitPontos     = 520.0;    // Take Profit (pontos do ativo)

//+--------------------------------------------------------------------------------------------------------------------------------------------+
//| INPUTS - HORÁRIOS                                                                                                                          |
//+--------------------------------------------------------------------------------------------------------------------------------------------+
input group "========== HORÁRIOS DE OPERAÇÃO =========="
input int      HoraInicio           = 9;        // Hora de início
input int      MinutoInicio         = 3;        // Minuto de início
input int      HoraFim              = 16;       // Hora de encerramento
input int      MinutoFim            = 50;        // Minuto de encerramento

//+--------------------------------------------------------------------------------------------------------------------------------------------+
//| INPUTS - FILTRO MÉDIA MÓVEL (OPÇÃO 1) + INCLINAÇÃO                                                                                         |
//+--------------------------------------------------------------------------------------------------------------------------------------------+
input group "========== FILTRO MÉDIA MÓVEL =========="
input bool     UsarFiltroMA         = true;     // Ativar filtro de Média Móvel
input int      PeriodoMA            = 21;       // Período da MA
input ENUM_MA_METHOD MetodoMA       = MODE_SMA; // Tipo de MA
input ENUM_APPLIED_PRICE PriceMA    = PRICE_TYPICAL; // Preço base
input ENUM_TIMEFRAMES TimeframeMA   = PERIOD_CURRENT; // Timeframe da MA
input double   ToleranciaMA_Pontos  = 2.0;      // Tolerância (pontos) para evitar flicker (Preço vs MA)

input group "========== INCLINAÇAO MÉDIA MÓVEL =========="
input bool     UsarInclinacaoMA     = true;     // Ativar filtro de inclinação da MA
input double   MinInclinacaoMA      = 30.0;     // Inclinação mínima exigida (em pontos)

//+--------------------------------------------------------------------------------------------------------------------------------------------+
//| INPUTS - FILTRO ADX + DI (OPÇÃO 3)                                                                                                         |
//+--------------------------------------------------------------------------------------------------------------------------------------------+
input group "========== FILTRO ADX + DI =========="
input bool     UsarFiltroADX        = true;     // Ativar filtro ADX
input int      PeriodoADX           = 14;       // Período do ADX
input double   MinADXParaTendencia  = 15.0;     // ADX mínimo para confirmar força
input ENUM_TIMEFRAMES TimeframeADX  = PERIOD_CURRENT; // Timeframe do ADX
input bool     ExigirForcaADX       = true;     // Bloquear se ADX < mínimo (sem força)

//+--------------------------------------------------------------------------------------------------------------------------------------------+
//| INPUTS - ANTI-CONSOLIDAÇÃO (RANGE)                                                                                                         |
//+--------------------------------------------------------------------------------------------------------------------------------------------+
input group "========== ANTI-CONSOLIDAÇÃO =========="
input bool     UsarFiltroRange      = true;     // Ativar filtro de range lateral
input double   MaxRangeConsolidacao = 0.30;     // Range máximo (%) para considerar lateral
input int      BarrasRange          = 20;       // Barras para cálculo do range

//+--------------------------------------------------------------------------------------------------------------------------------------------+
//| INPUTS - FILTRO MOVIMENTO DIRECIONAL                                                                                                       |
//+--------------------------------------------------------------------------------------------------------------------------------------------+
input group "========== FILTRO MOVIMENTO DIRECIONAL =========="
input bool     UsarFiltroMovimentoDirecional = true;  // Bloquear entradas a favor de movimento recente excessivo
input double   MaxMovimentoDirecionalPct     = 0.50;  // Movimento máximo permitido na direção do sinal (%)

//+--------------------------------------------------------------------------------------------------------------------------------------------+
//| INPUTS - AGRESSÃO                                                                                                                          |
//+--------------------------------------------------------------------------------------------------------------------------------------------+
input group "========== AGRESSÃO =========="
input int      TempoCalculoSaldo    = 9;       // Janela de agressão (segundos)
input double   SaldoAgressao        = 72.0;    // Limiar mínimo de volume líquido agredido (contratos)
input bool     InferirLadoSemFlags  = true;    // Inferir lado por variação de preço quando o tester não entregar BUY/SELL

//+--------------------------------------------------------------------------------------------------------------------------------------------+
//| VARIÁVEIS GLOBAIS                                                                                                                          |
//+--------------------------------------------------------------------------------------------------------------------------------------------+
CTrade trade;

static double tickSize         = 0;
static int    horarioInicioMin = 0;
static int    horarioFimMin    = 0;
static double stopsLevelCache  = 0;

static int      ultimoDia        = -1;

// Handles e Buffers - MA
static int      maHandle         = INVALID_HANDLE;
static double   maBuffer[];

// Handles e Buffers - ADX
static int      adxHandle        = INVALID_HANDLE;
static double   adxBuffer[];
static double   plusDiBuffer[];
static double   minusDiBuffer[];

// Janela de Agressão
struct AggressionEvent
  {
   long   time_msc;
   int    side;
   double metric_value;
  };
static AggressionEvent g_events[];
static double   g_netAggression        = 0;
static int      g_totalTicks           = 0;
static bool     g_aggressaoInicializada = false;
static ulong    g_nextTickFromMsc      = 0;
static double   g_lastTradePrice       = 0;
static int      g_lastTradeSide        = 0;

//+--------------------------------------------------------------------------------------------------------------------------------------------+
//| Expert initialization function                                                                                                             |
//+--------------------------------------------------------------------------------------------------------------------------------------------+
int OnInit()
  {
   trade.SetExpertMagicNumber(MagicNumber);
   trade.SetDeviationInPoints(50);
   trade.SetTypeFilling(ORDER_FILLING_RETURN);

   tickSize = SymbolInfoDouble(_Symbol, SYMBOL_TRADE_TICK_SIZE);
   if(tickSize == 0) { Print("ERRO: Tick size inválido!"); return(INIT_FAILED); }
   if(TempoCalculoSaldo <= 0 || SaldoAgressao <= 0) { Print("ERRO: Parâmetros de agressão inválidos!"); return(INIT_PARAMETERS_INCORRECT); }
   if(Volume <= 0 || StopLossPontos <= 0 || TakeProfitPontos <= 0) { Print("ERRO: Parâmetros de posição inválidos!"); return(INIT_PARAMETERS_INCORRECT); }

   horarioInicioMin = HoraInicio * 60 + MinutoInicio;
   horarioFimMin    = HoraFim    * 60 + MinutoFim;

   // Inicializa MA
   if(UsarFiltroMA)
     {
      maHandle = iMA(_Symbol, TimeframeMA, PeriodoMA, 0, MetodoMA, PriceMA);
      if(maHandle == INVALID_HANDLE) { Print("ERRO: Handle MA inválido!"); return(INIT_FAILED); }
      ArraySetAsSeries(maBuffer, true);
     }

   // Inicializa ADX
   if(UsarFiltroADX)
     {
      adxHandle = iADX(_Symbol, TimeframeADX, PeriodoADX);
      if(adxHandle == INVALID_HANDLE) { Print("ERRO: Handle ADX inválido!"); return(INIT_FAILED); }
      ArraySetAsSeries(adxBuffer, true);
      ArraySetAsSeries(plusDiBuffer, true);
      ArraySetAsSeries(minusDiBuffer, true);
     }

   return(INIT_SUCCEEDED);
  }

//+--------------------------------------------------------------------------------------------------------------------------------------------+
//| Expert deinitialization function                                                                                                           |
//+--------------------------------------------------------------------------------------------------------------------------------------------+
void OnDeinit(const int reason)
  {
   if(maHandle != INVALID_HANDLE) IndicatorRelease(maHandle);
   if(adxHandle != INVALID_HANDLE) IndicatorRelease(adxHandle);
  }

//+--------------------------------------------------------------------------------------------------------------------------------------------+
//| Expert tick function                                                                                                                       |
//+--------------------------------------------------------------------------------------------------------------------------------------------+
void OnTick()
  {
   MqlDateTime dt;
   TimeToStruct(TimeCurrent(), dt);

   if(dt.day != ultimoDia)
     {
      ultimoDia = dt.day;
      stopsLevelCache = SymbolInfoInteger(_Symbol, SYMBOL_TRADE_STOPS_LEVEL) * _Point;
      g_aggressaoInicializada = false;
      ArrayResize(g_events, 0); g_netAggression = 0; g_totalTicks = 0;
     }

   int agora = dt.hour * 60 + dt.min;
   if(agora < horarioInicioMin || agora > horarioFimMin) return;

   CalcularAgressao();
   if(ObterTicketPosicaoPropria() != 0) return;

   int sinal = AvaliarSinal();
   if(sinal == 0) return;

   if(UsarFiltroMovimentoDirecional && MovimentoExcessivoAFavor(sinal)) return;

   // === CAMADA 1: ANTI-CONSOLIDAÇÃO (RANGE) ===
   if(UsarFiltroRange && VerificarConsolidacao()) return;

   // === CAMADA 2: FILTROS DE TENDÊNCIA (MA + ADX) ===
   int tendMA  = VerificarTendenciaMA();
   int tendADX = VerificarTendenciaADX();

   bool podeOperar = true;

   if(sinal == +1) // Sinal de COMPRA
     {
      // 1. MA contrária (Baixa)
      if(UsarFiltroMA && tendMA == -1) podeOperar = false;
      
      // 2. MA fraca/neutra (Inclinação insuficiente) -> Bloqueia se Inclinacao estiver ativada
      if(UsarFiltroMA && UsarInclinacaoMA && tendMA == 0) podeOperar = false; 

      // 3. ADX contrário (Baixa)
      if(UsarFiltroADX && tendADX == -1) podeOperar = false;
      
      // 4. ADX fraco/lateral
      if(ExigirForcaADX && UsarFiltroADX && tendADX == 0) podeOperar = false;
     }
   else if(sinal == -1) // Sinal de VENDA
     {
      // 1. MA contrária (Alta)
      if(UsarFiltroMA && tendMA == +1) podeOperar = false;

      // 2. MA fraca/neutra (Inclinação insuficiente)
      if(UsarFiltroMA && UsarInclinacaoMA && tendMA == 0) podeOperar = false;

      // 3. ADX contrário (Alta)
      if(UsarFiltroADX && tendADX == +1) podeOperar = false;

      // 4. ADX fraco/lateral
      if(ExigirForcaADX && UsarFiltroADX && tendADX == 0) podeOperar = false;
     }

   if(!podeOperar)
     {
      return;
     }
     
   double MinimaAnt = iLow(_Symbol,PERIOD_CURRENT,1);
   double MaximaAnt = iHigh(_Symbol,PERIOD_CURRENT,1);
  
   // === EXECUÇÃO ===
   if(sinal == +1)
     {
      double ask = SymbolInfoDouble(_Symbol, SYMBOL_ASK);
      if(ask < MinimaAnt) AbrirPosicaoCompra(ask);
     }
   else if(sinal == -1)
     {
      double bid = SymbolInfoDouble(_Symbol, SYMBOL_BID);
      if(bid > MaximaAnt) AbrirPosicaoVenda(bid);
     }
  }

//+--------------------------------------------------------------------------------------------------------------------------------------------+
//| FILTRO 1: Média Móvel (Preço + INCLINAÇÃO)                                                                                               |
//+--------------------------------------------------------------------------------------------------------------------------------------------+
int VerificarTendenciaMA()
  {
   if(!UsarFiltroMA) return 0;
   
   if(maHandle == INVALID_HANDLE || CopyBuffer(maHandle, 0, 0, 7, maBuffer) < 7) return 0;
   
   double maAtual = maBuffer[0];
   double maAnterior = maBuffer[6];

   if(maAtual <= 0 || maAnterior <= 0) return 0;

   // --- Lógica de Inclinação ---
   if(UsarInclinacaoMA)
     {
      // Calcula a variação em pontos
      double variacao = maAtual - maAnterior;
      double limiar = MinInclinacaoMA * _Point;

      // Se a variação for menor que o limiar (positivo ou negativo), a MA está "reta"
      if(MathAbs(variacao) < limiar)
         return 0; // MA Neutra/Plana (Bloqueia entrada se ExigirForca estiver on)

      // Se a variação for suficiente, define a direção
      if(variacao > 0) return +1; // Inclinando para Cima
      if(variacao < 0) return -1; // Inclinando para Baixo
     }
   else
     {
      // Se Inclinacao estiver desativada, usa lógica simples de Preço vs MA
      double precoMedio = (SymbolInfoDouble(_Symbol, SYMBOL_BID) + SymbolInfoDouble(_Symbol, SYMBOL_ASK)) / 2.0;
      double tolerancia = ToleranciaMA_Pontos * _Point;

      if(precoMedio > maAtual + tolerancia) return +1;
      if(precoMedio < maAtual - tolerancia) return -1;
      return 0; // Preço na MA
     }

   return 0;
  }

//+--------------------------------------------------------------------------------------------------------------------------------------------+
//| FILTRO 2: ADX + DI                                                                                                                         |
//+--------------------------------------------------------------------------------------------------------------------------------------------+
int VerificarTendenciaADX()
  {
   if(!UsarFiltroADX) return 0;
   if(adxHandle == INVALID_HANDLE) return 0;
   
   if(CopyBuffer(adxHandle, 0, 0, 1, adxBuffer) < 1 ||
      CopyBuffer(adxHandle, 1, 0, 1, plusDiBuffer) < 1 ||
      CopyBuffer(adxHandle, 2, 0, 1, minusDiBuffer) < 1)
      return 0;

   double adx = adxBuffer[0];
   double pdi = plusDiBuffer[0];
   double mdi = minusDiBuffer[0];

   if(adx < MinADXParaTendencia) return 0; // Sem força direcional
   return (pdi > mdi) ? +1 : -1;
  }

//+--------------------------------------------------------------------------------------------------------------------------------------------+
//| FILTRO 3: Range Lateral (Consolidação)                                                                                                     |
//+--------------------------------------------------------------------------------------------------------------------------------------------+
bool VerificarConsolidacao()
  {
   if(MaxRangeConsolidacao <= 0 || BarrasRange <= 0) return false;

   double highs[], lows[];
   ArraySetAsSeries(highs, true); ArraySetAsSeries(lows, true);
   
   if(CopyHigh(_Symbol, PERIOD_CURRENT, 0, BarrasRange, highs) < BarrasRange ||
      CopyLow(_Symbol, PERIOD_CURRENT, 0, BarrasRange, lows) < BarrasRange)
      return false;

   double maxH = highs[ArrayMaximum(highs)];
   double minL = lows[ArrayMinimum(lows)];
   double mid  = (maxH + minL) / 2.0;
   if(mid == 0) return false;

   double rangePct = ((maxH - minL) / mid) * 100.0;
   return (rangePct < MaxRangeConsolidacao);
  }


//+--------------------------------------------------------------------------------------------------------------------------------------------+
//| FILTRO 4: Movimento Direcional Excessivo                                                                                                   |
//+--------------------------------------------------------------------------------------------------------------------------------------------+
bool MovimentoExcessivoAFavor(int sinal)
  {
   if(MaxMovimentoDirecionalPct <= 0) return false;

   double fechamentoAnterior = iClose(_Symbol, PERIOD_D1, 1);
   if(fechamentoAnterior <= 0) return false;

   double maximaDia = iHigh(_Symbol, PERIOD_D1, 0);
   double minimaDia = iLow(_Symbol, PERIOD_D1, 0);
   if(maximaDia <= 0 || minimaDia <= 0) return false;

   if(sinal == +1)
     {
      double altaPct = ((maximaDia - fechamentoAnterior) / fechamentoAnterior) * 100.0;
      if(altaPct >= MaxMovimentoDirecionalPct) return true;
     }
   else if(sinal == -1)
     {
      double quedaPct = ((minimaDia - fechamentoAnterior) / fechamentoAnterior) * 100.0;
      if(quedaPct <= -MaxMovimentoDirecionalPct) return true;
     }

   return false;
  }
//+--------------------------------------------------------------------------------------------------------------------------------------------+
//| AGRESSÃO & JANELA DE TICKS                                                                                                                 |
//| Captura incremental via CopyTicks(COPY_TICKS_TRADE), usando volume líquido agredido.                                                        |
//+--------------------------------------------------------------------------------------------------------------------------------------------+
void CalcularAgressao()
  {
   if(!g_aggressaoInicializada)
     {
      InicializarJanelaAgressao();
      g_aggressaoInicializada = true;
     }

   ProcessarNovosTicksDeNegocio();
   AtualizarJanelaAgressao((long)TimeCurrent() * 1000);
  }

void InicializarJanelaAgressao()
  {
   ArrayResize(g_events, 0);
   g_netAggression = 0;
   g_totalTicks = 0;
   g_nextTickFromMsc = 0;
   g_lastTradePrice = 0;
   g_lastTradeSide = 0;

   MqlTick ticks[];
   ulong inicio_msc = (ulong)((long)(TimeCurrent() - TempoCalculoSaldo) * 1000);
   int copied = CopyTicks(_Symbol, ticks, COPY_TICKS_TRADE, inicio_msc, 0);

   ulong maior_msc = inicio_msc;
   if(copied > 0)
     {
      for(int i = 0; i < copied; i++)
        {
         RegistrarNegocio(ticks[i]);
         if((ulong)ticks[i].time_msc > maior_msc)
            maior_msc = (ulong)ticks[i].time_msc;
        }
     }

   g_nextTickFromMsc = maior_msc + 1;
  }

void ProcessarNovosTicksDeNegocio()
  {
   if(g_nextTickFromMsc == 0)
      g_nextTickFromMsc = (ulong)((long)(TimeCurrent() - TempoCalculoSaldo) * 1000);

   MqlTick ticks[];
   int copied = CopyTicks(_Symbol, ticks, COPY_TICKS_TRADE, g_nextTickFromMsc, 0);
   if(copied <= 0)
      return;

   ulong maior_msc = g_nextTickFromMsc - 1;
   for(int i = 0; i < copied; i++)
     {
      if((ulong)ticks[i].time_msc < g_nextTickFromMsc)
         continue;

      RegistrarNegocio(ticks[i]);
      if((ulong)ticks[i].time_msc > maior_msc)
         maior_msc = (ulong)ticks[i].time_msc;
     }

   g_nextTickFromMsc = maior_msc + 1;
  }

int ClassificarLadoAgressao(const MqlTick &tick)
  {
   bool isBuy = ((tick.flags & TICK_FLAG_BUY) != 0);
   bool isSell = ((tick.flags & TICK_FLAG_SELL) != 0);

   if(isBuy && !isSell) return +1;
   if(isSell && !isBuy) return -1;

   if(InferirLadoSemFlags && g_lastTradePrice > 0)
     {
      if(tick.last > g_lastTradePrice) return +1;
      if(tick.last < g_lastTradePrice) return -1;
      return g_lastTradeSide;
     }

   return 0;
  }

double ObterVolumeNegocio(const MqlTick &tick)
  {
   if(tick.volume_real > 0)
      return tick.volume_real;
   if(tick.volume > 0)
      return (double)tick.volume;
   return 0.0;
  }

void RegistrarNegocio(const MqlTick &tick)
  {
   if((tick.flags & TICK_FLAG_LAST) == 0)
      return;

   int side = ClassificarLadoAgressao(tick);
   if(side == 0)
     {
      if(tick.last > 0)
         g_lastTradePrice = tick.last;
      return;
     }

   double volume_agredido = ObterVolumeNegocio(tick);
   if(volume_agredido <= 0)
     {
      if(tick.last > 0)
         g_lastTradePrice = tick.last;
      return;
     }

   AggressionEvent ev;
   ev.time_msc = tick.time_msc;
   ev.side = side;
   ev.metric_value = volume_agredido;

   int n = ArraySize(g_events) + 1;
   ArrayResize(g_events, n);
   g_events[n - 1] = ev;

   g_netAggression += ev.side * ev.metric_value;
   g_totalTicks = n;
   g_lastTradePrice = tick.last;
   g_lastTradeSide = side;
  }


void AtualizarJanelaAgressao(long agora_msc)
  {
   long limite = agora_msc - (long)TempoCalculoSaldo * 1000;
   int total = ArraySize(g_events), rem = 0;
   while(rem < total && g_events[rem].time_msc < limite)
     { g_netAggression -= g_events[rem].side * g_events[rem].metric_value; rem++; }
   if(rem > 0)
     {
      for(int i = rem; i < total; i++) g_events[i-rem] = g_events[i];
      ArrayResize(g_events, total - rem);
     }
   g_totalTicks = ArraySize(g_events);
  }

int AvaliarSinal()
  {
   double saldo = g_netAggression;
   if(g_totalTicks < 10) return 0;
   if(saldo >= SaldoAgressao) return +1;
   if(saldo <= -SaldoAgressao) return -1;
   return 0;
  }
//+--------------------------------------------------------------------------------------------------------------------------------------------+
//| EXECUÇÃO                                                                                                                                   |
//+--------------------------------------------------------------------------------------------------------------------------------------------+
double NormalizarPreco(double p) { return (tickSize==0) ? NormalizeDouble(p,_Digits) : NormalizeDouble(MathRound(p/tickSize)*tickSize,_Digits); }

void AbrirPosicaoCompra(double p)
  {
   p=NormalizarPreco(p); double sl=NormalizarPreco(p-StopLossPontos), tp=NormalizarPreco(p+TakeProfitPontos);
   if(stopsLevelCache>0) { if(MathAbs(p-sl)<stopsLevelCache) sl=NormalizarPreco(p-stopsLevelCache); if(MathAbs(tp-p)<stopsLevelCache) tp=NormalizarPreco(p+stopsLevelCache); }
   if(trade.Buy(Volume,_Symbol,p,sl,tp,string(MagicNumber)))
     { Print("COMPRA | ",p); }
   else Print("ERRO COMPRA: ",trade.ResultRetcodeDescription());
  }

void AbrirPosicaoVenda(double p)
  {
   p=NormalizarPreco(p); double sl=NormalizarPreco(p+StopLossPontos), tp=NormalizarPreco(p-TakeProfitPontos);
   if(stopsLevelCache>0) { if(MathAbs(sl-p)<stopsLevelCache) sl=NormalizarPreco(p+stopsLevelCache); if(MathAbs(p-tp)<stopsLevelCache) tp=NormalizarPreco(p-stopsLevelCache); }
   if(trade.Sell(Volume,_Symbol,p,sl,tp,string(MagicNumber)))
     { Print("VENDA | ",p); }
   else Print("ERRO VENDA: ",trade.ResultRetcodeDescription());
  }

ulong ObterTicketPosicaoPropria()
  {
   for(int i=PositionsTotal()-1; i>=0; i--)
     if(PositionGetSymbol(i)==_Symbol && PositionGetInteger(POSITION_MAGIC)==MagicNumber)
       return (ulong)PositionGetInteger(POSITION_TICKET);
   return 0;
  }

