from telegram import Update
from telegram.ext import Application, CommandHandler, ContextTypes

from .alerts import AlertService


def build_application(
    token: str, alerts: AlertService, status_text, define_profile, choose_timeframe, stats_text, ema_period: int = 15
) -> Application:
    application = Application.builder().token(token).build()

    async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if update.effective_message:
            await update.effective_message.reply_text(
                "Bot activo. Usa /status para ver el proveedor y el Volume Profile 4h, "
                "/last para la última señal, /stats para los resultados, /define HH:MM DD/MM/YY para definir el perfil 4h "
                "y /temporalidad 1h, 15m o 5m para elegir las velas de las alertas. "
                "Al cierre de cada vela de esa temporalidad se busca: toque de una zona HVN, "
                f"divergencia RSI posterior y cierre cruzando la EMA({ema_period}). La alerta final trae "
                "entrada, SL y TP sugeridos; el bot nunca envía órdenes."
            )

    async def status(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if update.effective_message:
            await update.effective_message.reply_text(status_text())

    async def last(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.effective_message:
            return
        signal = alerts.last_signal
        if signal is None:
            await update.effective_message.reply_text("Todavía no hay señales.")
        else:
            reason = signal.reason if len(signal.reason) <= 400 else f"{signal.reason[:397]}..."
            await update.effective_message.reply_text(
                f"Última señal: {signal.direction} {signal.timeframe} | entrada {signal.entry:,.2f} | "
                f"SL {signal.stop_loss:,.2f} | TP {signal.take_profit:,.2f} | riesgo {signal.risk_pct:.2f}%\n"
                f"Motivo: {reason}"
            )

    async def stats(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if update.effective_message:
            await update.effective_message.reply_text(await stats_text())

    async def define(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.effective_message:
            return
        try:
            message = await define_profile(context.args, update.effective_chat.id if update.effective_chat else None)
        except ValueError as exc:
            message = f"Error: {exc}"
        except Exception:
            message = "No se pudo cargar el histórico. Revisa los logs e inténtalo de nuevo."
        await update.effective_message.reply_text(message)

    async def timeframe(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.effective_message:
            return
        try:
            message = await choose_timeframe(context.args, update.effective_chat.id if update.effective_chat else None)
        except ValueError as exc:
            message = f"Error: {exc}"
        await update.effective_message.reply_text(message)

    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("status", status))
    application.add_handler(CommandHandler("last", last))
    application.add_handler(CommandHandler("stats", stats))
    application.add_handler(CommandHandler("define", define))
    application.add_handler(CommandHandler("temporalidad", timeframe))
    return application
