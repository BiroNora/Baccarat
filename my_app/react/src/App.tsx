import Betting from "./components/Betting";
import BurningCards from "./components/BurningCards";
import Cards from "./components/Cards";
import CutSlider from "./components/CutSlider";
import HeaderTitles from "./components/HeaderTitles";
import Loading from "./components/Loading";
import Restart from "./components/RestartGame";
import StandardGame from "./components/StandardGame";
import { AnimatePresence, motion } from "motion/react";
import { AuthError } from "./utilities/auth-constans";
import { AuthModal } from "./components/AuthModal";
import { ConflictModal } from "./components/ConflictModal";
import { ErrorPage } from "./components/ErrorPage";
import { ForgotPasswordModal } from "./components/ForgotPasswordModal";
import { OutOfTokens } from "./components/OutOfTokens";
import { ProfileModal } from "./components/ProfileModal";
import { Reloading } from "./components/Reloading";
import { RoadMap } from "./components/RoadMap";
import { Shifting } from "./components/Shifting";
import { Shuffling } from "./components/Shuffling";
import { Toaster } from "react-hot-toast";
import { defaultToastOptions } from "./utilities/toast-config";
import { showAuthError } from "./utilities/utils";
import { useGameStateMachine } from "./hooks/useGameStateMachine";
import { useState } from "react";

function App() {
  const [isAuthOpen, setIsAuthOpen] = useState(false);
  const [isProfileOpen, setIsProfileOpen] = useState(false);
  const {
    gameState,
    handleCloseNewPassCase,
    handleConflict,
    handleForgotPassword,
    handleForgotPasswordSubmit,
    handleLogin,
    handlePlaceBet,
    handleRegister,
    handleRetakeBet,
    handleShiftingFirstPhaseEnd,
    handleShoeCut,
    handleSkipAuth,
    handleStartGame,
    handleUpdateUsername,
    initDeckLen,
    isGuest,
    isWFSR,
    roadmapMap,
    tokens,
  } = useGameStateMachine();

  function PageWrapper({ children }: React.PropsWithChildren<object>) {
    return (
      <motion.div
        initial={{ opacity: 0 }}
        animate={{ opacity: 1 }}
        exit={{ opacity: 0 }}
        transition={{ duration: 2, ease: "easeOut" }}
      >
        {children}
      </motion.div>
    );
  }

  // Segédfg, megnyitja a login modalt a betting felületen sikeres
  // jelszó módosítás után
  const handlePasswordResetAndOpenLogin = async (
    token: string,
    password: string,
  ) => {
    const result = await handleForgotPasswordSubmit(token, password);
    if (result?.status === "IC") {
      handleCloseNewPassCase();
      return result;
    }
    showAuthError(AuthError.PASSWORD_CHANGED);
  };

  return (
    <>
      <HeaderTitles />
      <AnimatePresence>
        {isAuthOpen && (
          <AuthModal
            onClose={() => {
              setIsAuthOpen(false);
            }}
            onLogin={handleLogin}
            onRegister={handleRegister}
            onHandleForgotPassword={handleForgotPassword}
          />
        )}
      </AnimatePresence>
      <AnimatePresence>
        {isProfileOpen && (
          <ProfileModal
            onClose={() => setIsProfileOpen(false)}
            username={gameState.username || ""}
            handleSave={handleUpdateUsername}
          />
        )}
      </AnimatePresence>
      <Toaster
        position="top-center"
        containerStyle={{
          top: "40%",
        }}
        toastOptions={defaultToastOptions}
      />
      <AnimatePresence mode="wait">
        {(() => {
          const phase = gameState.currentGameState;

          switch (phase) {
            case "LOADING":
              return (
                <div>
                  <PageWrapper>
                    <Loading
                      onOpenAuth={() => setIsAuthOpen(true)}
                      onSkipAuth={() => handleSkipAuth()}
                      isAuthOpen={isAuthOpen}
                      isWFSR={isWFSR}
                    />
                  </PageWrapper>
                </div>
              );
            case "SHUFFLING":
              return (
                <div>
                  <PageWrapper>
                    <Shuffling />
                  </PageWrapper>
                </div>
              );
            case "CUTSLIDER":
              return (
                <div>
                  <PageWrapper>
                    <div className="cards-wrapper"></div>
                    <CutSlider
                      onConfirm={handleShoeCut}
                      initDeckLen={initDeckLen}
                    />
                  </PageWrapper>
                </div>
              );
            case "SHIFTING_THE_STACKS":
              return (
                <div>
                  <PageWrapper>
                    <Shifting onAnimationEnd={handleShiftingFirstPhaseEnd} />
                  </PageWrapper>
                </div>
              );
            case "BURNING_CARDS":
              return (
                <div>
                  <PageWrapper>
                    <div className="cards-wrapper"></div>
                    <BurningCards
                      gameState={gameState}
                      initDeckLen={initDeckLen}
                    />
                  </PageWrapper>
                </div>
              );
            case "INIT_GAME":
              return <div></div>;
            case "BETTING":
              return (
                <div className="game-container-fullscreen">
                  <motion.div
                    key="betting-container"
                    initial={{ opacity: 0 }}
                    animate={{ opacity: 1 }}
                    transition={{ duration: 1, ease: "easeOut" }}
                  >
                    <div className="cards-wrapper">
                      <Cards
                        gameState={gameState}
                        initDeckLen={initDeckLen}
                        isGuest={isGuest}
                        username={gameState.username || ""}
                        onOpenAuth={() => setIsAuthOpen(true)}
                        onOpenProfile={() => setIsProfileOpen(true)}
                      />
                    </div>

                    <RoadMap roadmapMap={roadmapMap} />

                    <Betting
                      gameState={gameState}
                      onPlaceBet={handlePlaceBet}
                      retakeBet={handleRetakeBet}
                      onStartGame={handleStartGame}
                      isWFSR={isWFSR}
                    />
                  </motion.div>
                </div>
              );
            case "MAIN_STAND":
              return (
                <div>
                  <PageWrapper>
                    <div className="cards-wrapper"></div>
                    <StandardGame gameState={gameState} />
                  </PageWrapper>
                </div>
              );
            case "FORGOT_PASSWORD":
              return (
                <div>
                  <PageWrapper>
                    <ForgotPasswordModal
                      onCloseForm={handleCloseNewPassCase}
                      onResetSubmit={handlePasswordResetAndOpenLogin}
                    />
                  </PageWrapper>
                </div>
              );
            case "CONFLICT": {
              const targetUserId =
                gameState.conflict_data?.target_user_id ?? "";
              return (
                <div>
                  <PageWrapper>
                    <ConflictModal
                      onResolve={(versionNew) =>
                        handleConflict(versionNew, targetUserId)
                      }
                      conflictData={gameState.conflict_data}
                    />
                  </PageWrapper>
                </div>
              );
            }
            case "OUT_OF_TOKENS":
              return (
                <div>
                  <PageWrapper>
                    <OutOfTokens />
                  </PageWrapper>
                </div>
              );
            case "RESTART_GAME":
              return (
                <div>
                  <PageWrapper>
                    <Restart currTokens={tokens}/>
                  </PageWrapper>
                </div>
              );
            case "ERROR":
              return (
                <div>
                  <PageWrapper>
                    <ErrorPage />
                  </PageWrapper>
                </div>
              );
            case "RELOADING":
              return (
                <div>
                  <PageWrapper>
                    <Reloading />
                  </PageWrapper>
                </div>
              );
            default:
              return (
                <div>
                  <PageWrapper>
                    <ErrorPage />
                  </PageWrapper>
                </div>
              );
          }
        })()}
      </AnimatePresence>
    </>
  );
}

export default App;
