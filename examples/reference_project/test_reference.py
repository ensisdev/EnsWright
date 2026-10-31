from redstonetest import Scenario

def test_permission(redstone):
    redstone.player('PytestBot')
    scenario=(Scenario('permission')
      .call('player.command',player='PytestBot',command='rtref restricted')
      .call('player.messages',player='PytestBot',save='messages')
      .contains('$messages','denied'))
    assert redstone.run(scenario)['passed']
