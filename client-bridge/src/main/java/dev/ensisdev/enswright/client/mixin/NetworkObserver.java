package dev.ensisdev.enswright.client.mixin;

import dev.ensisdev.enswright.client.EnsClient;

import net.minecraft.client.network.ClientPlayNetworkHandler;
import net.minecraft.network.packet.s2c.play.*;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.injection.At;
import org.spongepowered.asm.mixin.injection.Inject;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfo;
import java.util.Map;

/** Intermediary method ids are deliberately pinned to Minecraft 1.21.4.
 * Class literals/parameter descriptors are remapped by Tiny Remapper.
 */
@Mixin(value = ClientPlayNetworkHandler.class, remap = false)
public class NetworkObserver {
    @Inject(method = "method_34083", at = @At("TAIL"), remap = false)
    private void title(TitleS2CPacket packet, CallbackInfo ci) {
        EnsClient.observe("hud.title", Map.of("text", packet.text().getString()));
    }
    @Inject(method = "method_34082", at = @At("TAIL"), remap = false)
    private void subtitle(SubtitleS2CPacket packet, CallbackInfo ci) {
        EnsClient.observe("hud.subtitle", Map.of("text", packet.text().getString()));
    }
    @Inject(method = "method_11078", at = @At("TAIL"), remap = false)
    private void bossbar(BossBarS2CPacket packet, CallbackInfo ci) {
        EnsClient.observe("hud.bossbar-update", Map.of("received", true));
    }
    @Inject(method = "method_11077", at = @At("TAIL"), remap = false)
    private void particle(ParticleS2CPacket packet, CallbackInfo ci) {
        EnsClient.observe("world.particle-packet", Map.of("received", true));
    }
    @Inject(method = "method_11146", at = @At("TAIL"), remap = false)
    private void sound(PlaySoundS2CPacket packet, CallbackInfo ci) {
        EnsClient.observe("world.sound-packet", Map.of("received", true));
    }
    @Inject(method = "method_11144", at = @At("TAIL"), remap = false)
    private void scoreboard(ScoreboardObjectiveUpdateS2CPacket packet, CallbackInfo ci) {
        EnsClient.observe("hud.scoreboard-update", Map.of("received", true));
    }
}
