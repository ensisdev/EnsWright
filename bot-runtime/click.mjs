export async function clickWithConfirmation(bot, slot, button, mode, allowUnconfirmed = false) {
  try {
    await bot.clickWindow(slot, button, mode);
    return {sent: true, confirmation: 'library-completed'};
  } catch (error) {
    if (!allowUnconfirmed || !/^Server didn't respond to transaction for clicking on slot \d+ on window with id \d+\.$/.test(error.message)) throw error;
    return {sent: true, confirmation: 'timed-out', warning: error.message,
      requires: 'Verify actual server state and events; no transaction acknowledgement was received'};
  }
}
